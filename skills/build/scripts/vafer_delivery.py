"""Evidence shared by the task gate, review, and read-only run inspection."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess

from vafer_lock import RUNNING, Refuse, running
from vafer_verify import patient, read_record, set_aside
from vafer_workspace import prepare_output, redirected

MARKER = "removed.json"  # there while a rerun without the change has project files swapped out
PENDING = "pending.json"  # there from just before a commit until the ledger has its entry
DIFF = ("diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")  # whatever the repo config


def append(path, entry):
    """Add one JSON line, on a line of its own also when the last one was cut off."""
    with path.open("a+b") as fh:
        torn = fh.seek(0, os.SEEK_END) and (fh.seek(-1, os.SEEK_END), fh.read(1))[1] != b"\n"
        fh.write((b"\n" if torn else b"") + json.dumps(entry, ensure_ascii=False).encode("utf-8") + b"\n")
        fh.flush()
        os.fsync(fh.fileno())


def read_lines(path):
    """The entries of such a file, oldest first, and how many lines cannot be read. Only a line feed ends a line here."""
    entries, bad = [], 0
    for line in path.read_bytes().decode("utf-8", "replace").split("\n") if path.is_file() else []:
        try:
            entry = json.loads(line) if line.strip() else None
        except ValueError:
            entry = line
        if isinstance(entry, dict):
            entries.append(entry)
        elif line.strip():
            bad += 1
    return entries, bad


def write_whole(path, value):
    """Write a JSON record that is on disk either completely or not at all."""
    draft = path.with_name(path.name + ".tmp")
    with draft.open("w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=1)
        fh.flush()
        os.fsync(fh.fileno())
    patient(lambda: os.replace(draft, path))


def record(run, state, action, result, task=None, actor=None, created=False,
           reason="approved plan in current checkout"):
    """Use a fixed schema. No environment, command strings, test output or file contents."""
    event = dict(time=datetime.now(timezone.utc).isoformat(), action=action, task=task, result=result,
                 actor=actor or "vafer:build", repo=state["repo"], path=str(run.resolve()),
                 base=state["base"], branch=state["branch"], workspace="in-place", created=created,
                 reason=reason, version=state.get("version", "unknown"))
    append(run / "events.jsonl", event)


def has_text(path):
    try:
        return bool(path.read_bytes().strip())
    except OSError:
        return False


def task_review(run, tid, commit) -> dict:
    """What an independent reader wrote about this commit of a task, or {} when there is no such record."""
    try:
        review = json.loads((run / f"logs/{tid}-review.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not (isinstance(review, dict) and review.get("task") == tid and review.get("commit") == commit
            and review.get("independent") is True and isinstance(review.get("reviewer"), str)
            and review["reviewer"].strip().lower() not in ("", "self", "implementer", "same-session")):
        return {}
    return review


def rejection(run, tid, commit) -> str:
    """Why the independent review rejects this commit of a task, on one line, or "" when it does not."""
    review = task_review(run, tid, commit)
    if review.get("met") is not False:
        return ""
    return " ".join(str(review.get("evidence") or "").split()) or "the review gives no evidence"


def pending_reviews(run, state, history, done):
    """The finished high-risk tasks whose commit no independent review has accepted. history is that of standing()."""
    pending = []
    for task in state["tasks"]:
        tid = task["id"]
        if tid not in done or task.get("risk") != "high":
            continue
        review, proof = task_review(run, tid, history[tid][-1]["commit"]), history[tid][-1].get("proof")
        exempt = isinstance(proof, dict) and proof.get("result") == "exempt"
        # the gate writes the removed log; a run from 0.9 has one saved by hand
        logged = has_text(run / f"logs/{tid}.log") and (
            exempt or any(has_text(run / f"logs/{tid}{suffix}") for suffix in ("-removed.log", "-red.log")))
        if not (logged and review.get("met") is True
                and all(isinstance(review.get(k), str) and review[k].strip() for k in ("evidence", "red"))):
            pending.append(tid)
    return pending


def git_run(repo, *args, data=None, index=None):
    """Run git and return the finished process, whatever its exit code. index names a file to use as the index."""
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True, input=data,
                          env={**os.environ, "GIT_INDEX_FILE": str(index)} if index else None)


def git(repo, *args, raw=False, **more):
    """The output of a git command that has to succeed: stripped text, or the exact bytes with raw."""
    p = git_run(repo, *args, **more)
    if p.returncode:
        raise ValueError(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
    return p.stdout if raw else p.stdout.decode("utf-8", "replace").strip()


def changed(repo) -> list:
    """Repo-relative paths that differ from HEAD or are untracked, minus ignored files, untracked bytecode and whatever
    is untracked in VAFER's own folder."""
    return [name for _, name in changes(repo)]


def changes(repo) -> list:
    """The same as (git's two letters, path); "??" stands for an untracked file."""
    # without the lock that git takes to refresh its index: a reader must not get in the way of a gate that commits
    check = git_run(repo, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if check.returncode:
        raise ValueError("git status failed, working tree state unknown")
    raw = check.stdout.decode("utf-8", "replace")
    parts, out = iter(raw.split("\0")), []
    for entry in filter(None, parts):
        if entry[:2] != "??" or not re.search(r"^\.vafer/|(^|/)__pycache__/|\.pyc$", entry[3:]):
            out.append((entry[:2], entry[3:]))
        if entry[0] in "RC":  # a rename or copy is followed by its source path
            out.append((entry[:2], next(parts, "")))
    return out


def declared(state) -> list:
    """Every file that a task of the plan names."""
    return list(dict.fromkeys(name for task in state["tasks"] for name in task["files"]))


def survey(repo) -> tuple:
    """What tidy() has to know about the time before a command: the folders of the project, and its .gitignore files with
    their content. Of untracked folders, empty ones included, git names the topmost, so what is below is looked up here."""
    root = Path(repo).resolve()
    shown, hidden = (git(repo, "ls-files", "-z", "--others", "--directory", "--exclude-standard", kind, raw=True)
                     .decode("utf-8", "replace").split("\0") for kind in ("--cached", "--ignored"))
    shown, hidden = ([name for name in names if not name.startswith(".vafer/")] for names in (shown, hidden))
    found = {root / name for name in {name.rpartition("/")[0] for name in shown + hidden}}
    found |= {folder for path in found for folder in path.parents if folder.is_relative_to(root)}
    folders = set(filter(Path.is_dir, found))
    skip = {root / name for name in hidden if name.endswith("/")}
    todo = [root / name for name in shown if name.endswith("/")]
    while todo:
        folder = todo.pop()
        folders.add(folder)
        if folder in skip or redirected(folder):
            continue
        try:
            todo += [Path(entry.path) for entry in os.scandir(folder) if entry.is_dir(follow_symlinks=False)]
        except OSError:  # one that nobody may read: git cannot either
            continue
    return folders, {path: data for folder in folders if (data := content(path := folder / ".gitignore")) is not None}


def content(path):
    try:
        return path.read_bytes()
    except OSError:
        return None


def tidy(repo, run, tid, seen, left, known) -> list:
    """Move the files that a command of this script left behind to logs/<tid>-left and add their names to the list left:
    untracked ones that no task declares. seen is the survey before the command, known names the files that had changed
    before or may change. When another tracked file has changed, or a .gitignore, so that ignored files of the user can
    look new, nothing is moved. A new .gitignore in a folder that the command made hides nothing of the user's.
    Returns the .gitignore files that changed."""
    root, (folders, rules), state, now = Path(repo).resolve(), seen, read_record(run / "run.json"), changes(repo)
    altered = {path for path, data in rules.items() if path.parent.is_dir() and content(path) != data}
    fresh = {root / name for _, name in now if Path(name).name == ".gitignore"} - rules.keys()
    ignoring = sorted(path.relative_to(root).as_posix() for path in altered | {path for path in fresh if path.parent in folders})
    if ignoring or any(letters != "??" and name not in known for letters, name in now):
        return ignoring
    kept, moved = {*known, *declared(state)}, []
    if names := [name for letters, name in now if letters == "??" and name not in kept]:
        prepare_output(run, tasks=state["tasks"])  # a run started by an older version does not ignore the folder yet
        try:
            set_aside(repo, names, left_folder(run, tid), folders, moved)
        finally:
            left += moved
            if moved:
                record(run, state, "gate", "moved", tid, reason=f"moved to logs/{tid}-left: " + ", ".join(moved))
    return []


def left_folder(run, tid) -> Path:
    return run / "logs" / f"{tid}-left"


@contextmanager
def owning_up(run, tid, trace):
    """An error that ends a command also says what the command had moved or replaced until then. trace holds both lists."""
    try:
        yield
    except (Refuse, OSError, ValueError) as exc:
        said = [str(exc)]
        if trace["left"]:
            said.append(f"moved to {left_folder(run, tid).as_posix()}: " + listed(sorted(set(trace["left"]))))
        if trace["kept"]:
            said.append("replaced edits, kept " + ", ".join(trace["kept"]))
        if len(said) == 1:
            raise
        raise Refuse("; ".join(said)) from exc


def few(names, most=5) -> list:
    """The first five names, or as many as given, and how many more there are."""
    return [*names[:most], *([f"and {len(names) - most} more"] if len(names) > most else [])]


def listed(names) -> str:
    """Names as an error shows them."""
    return ", ".join(few(names, 10))


def ignored(repo, names) -> list:
    """Those of these files that git ignores, so that no commit will hold them. A tracked file is never one of them."""
    p = git_run(repo, "check-ignore", "-z", "--stdin", data="".join(name + "\0" for name in names).encode("utf-8"))
    if p.returncode > 1:  # 1 means that it ignores none of them
        raise ValueError("git check-ignore failed: " + p.stderr.decode("utf-8", "replace").strip())
    return list(filter(None, p.stdout.decode("utf-8", "replace").split("\0")))


def project_file(root, name):
    """The path of a declared file. A link, a folder or a way out of the project is refused."""
    path = root / name
    if not path.resolve().is_relative_to(root) or path.is_symlink() or path.is_dir():
        raise ValueError("expected a project file: " + name)
    return path


def interrupted(run):
    """What a killed gate left behind, for commands that only report."""
    for name, todo in ((MARKER, "put the task's files back"), (PENDING, "finish its record")):
        path = (run / name).resolve()
        if not path.exists():
            continue
        try:
            marker = json.loads(path.read_text(encoding="utf-8-sig"))
            found = {"task": marker["task"], "files": list(marker["work"]) if name == MARKER else []}
        except (OSError, ValueError, KeyError, TypeError):
            found = {"task": None, "files": []}
        return {"marker": str(path), **found, "next": f"run start, gate or package to {todo}"}
    return None


def at_work(repo, run):
    """What a command that only reads has to say about the gate: (a sentence while one runs, what a killed one left
    behind, the sentence on either or ""). A running gate has the same files as a killed one."""
    cut = interrupted(run)
    if running(repo):
        busy = f"{RUNNING}: wait until it has ended, then run this command again"
        return busy, None, busy
    cut = cut and interrupted(run)  # one that has ended in the meantime has cleared up
    return None, cut, f"a gate was interrupted, see {cut['marker']}: {cut['next']}" if cut else ""


def unwanted(stray, ignoring) -> list:
    """The files to name in a refusal, a changed .gitignore first: it can be why the others are there."""
    return [*ignoring, *sorted(set(stray) - set(ignoring))]


def payload(repo, files, dirty, head, ignoring=()):
    """Only one writer in this checkout. Reject other inputs and changes made during testing. ignoring names the .gitignore
    files that a command changed: with one of them, files that git ignored before are among the others."""
    if stray := set(dirty) - set(files):
        raise ValueError("unrelated edits prevent an isolated test: " + listed(unwanted(stray, ignoring)))
    root = Path(repo).resolve()
    snapshot = {}
    for name in files:
        path = project_file(root, name)
        if not path.exists():
            snapshot[name] = None
            continue
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        snapshot[name] = (path.stat().st_mode, digest.digest())
    return head, snapshot


def check_started(run):
    """For the commands that explain a folder: any folder of VAFER, or none, can be what the user asks about."""
    if not (run / "run.json").is_file():
        raise Refuse(f"no build was started in {run}: the folder has no run.json")


def inspect_run(run):
    """An interruption may leave the branch switched. Inspect without calling start/status."""
    from vafer_workspace import output_dir
    check_started(run)
    state = json.loads((run / "run.json").read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or not isinstance(state.get("repo"), str):
        raise ValueError("invalid run record")
    repo = state["repo"]
    output_dir(repo, run)

    def look(*args):
        return git(repo, "--no-optional-locks", *args, raw=True).decode("utf-8", "replace")

    events, malformed = read_lines(run / "events.jsonl")
    busy, cut, _ = at_work(repo, run)
    status = look("status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=normal").split("\0")
    return 0, dict(ok=True, workspace="in-place", branch=look("branch", "--show-current").strip(),
                   **{"from": state.get("from")}, run_branch=state.get("branch"),
                   path=str(run.resolve()), base=state.get("base"), head=look("rev-parse", "HEAD").strip(),
                   dirty=[x[3:] for x in status if x and not x.startswith(("!!", "?? .vafer/"))],
                   ignored=[x[3:] for x in status if x.startswith("!!")],
                   worktrees=[x[9:] for x in look("worktree", "list", "--porcelain", "-z").split("\0")
                              if x.startswith("worktree ")], events=events, unreadable=malformed,
                   origin="recorded" if events else "unknown", disposition="keep",
                   running=busy, interrupted=cut)
