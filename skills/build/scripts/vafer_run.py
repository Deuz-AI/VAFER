"""The state of a Build run, read from run.json, the ledger and git. Used by every command."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import re

from vafer_delivery import PENDING, append, git, git_run, pending_reviews, read_lines, record, rejection, write_whole
from vafer_lock import Refuse, alone, await_index
from vafer_plan import fingerprint, read_text
from vafer_proof import move_branch, proof_report, restore
from vafer_verify import patient, read_record
from vafer_workspace import FIX, output_dir, prepare_output


def is_ancestor(repo, commit, head="HEAD") -> bool:
    return bool(commit) and git_run(repo, "merge-base", "--is-ancestor", commit, head).returncode == 0


def branch_of(repo) -> str:
    p = git_run(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if p.returncode:
        raise Refuse("HEAD is detached; check out a branch first")
    return p.stdout.decode("utf-8").strip()


def command(state, run, name, options="") -> str:
    """A command line of vafer_build.py, as a brief prints it. Every shell takes forward slashes."""
    script = Path(__file__).resolve().with_name("vafer_build.py")
    return f'{state.get("python") or "python"} "{script.as_posix()}" {name} "{Path(run).as_posix()}" {options}'.rstrip()


def current_inputs(state):
    try:
        return state.get("fingerprint") == fingerprint(read_text(state["plan"]), read_text(state["spec"]) if state.get("spec") else "")
    except OSError:
        return False


@contextmanager
def checkout(run, seconds):
    """Hold the checkout of this run alone, waiting for another command at most this long."""
    repo = read_record(run / "run.json").get("repo")
    with alone(repo if isinstance(repo, str) else load(run, reporting=True)["repo"], seconds):
        yield


def load(run: Path, *, reporting=False) -> dict:
    """The record of a run. Unless the caller only reports, what a killed gate left behind is finished first."""
    if not (run / "run.json").is_file():
        raise Refuse(f"{run / 'run.json'} missing; run start first")
    state = read_record(run / "run.json")
    if not {"plan", "repo", "branch", "base", "tasks", "suite"} <= state.keys() or not isinstance(state["tasks"], list):
        raise Refuse("invalid run.json, cannot verify the run")
    output_dir(state["repo"], run)
    if not reporting:
        restore(state["repo"], run)
    if branch_of(state["repo"]) != state["branch"]:
        raise Refuse(f"HEAD is not on {state['branch']}; switch back to it first")
    if not reporting:
        settle(run, state)
    if not reporting and not current_inputs(state):
        raise Refuse("plan or spec changed or unverified, start a new run")
    return state


def ledger(run: Path) -> dict:
    """Ledger entries per task, oldest first; a torn line is skipped."""
    by = {}
    for entry in read_lines(run / "ledger.jsonl")[0]:
        if isinstance(entry.get("task"), str):
            by.setdefault(entry["task"], []).append(entry)
    return by


def keep(run, state, entry):
    """Write one attempt into the ledger. From then on nothing is pending."""
    append(run / "ledger.jsonl", entry)
    forget(run)
    record(run, state, "gate", entry["result"], entry["task"])


def forget(run):
    patient(lambda: (run / PENDING).unlink(missing_ok=True))


def announce(run, state, entry, files, head, tree, message):
    """Write down the entry of a commit that is about to be made on head, for a gate that dies before its ledger line.
    files are all that the task may change."""
    prepare_output(run, tasks=state["tasks"])  # a run started by an older version does not ignore the record yet
    write_whole(run / PENDING, {"task": entry["task"], "head": head, "tree": tree, "message": message,
                                "files": files, "entry": entry})


def settle(run, state):
    """Finish what a gate announced and did not record. The commit it made gets its entry. One that a hook rewrote is
    taken back, for nothing has tested it, and its files stay on disk. Whatever else HEAD is stays as it is."""
    if not (run / PENDING).exists():
        return
    repo, found = state["repo"], read_record(run / PENDING)
    await_index(repo)  # the git process of a killed gate can still be about to commit
    parents, tree, message = git(repo, "log", "-1", "--no-show-signature", "--no-color", "--encoding=UTF-8", "--format=%P%n%T%n%B",
                                 raw=True).decode("utf-8", "replace").split("\n", 2)
    entry, files, head = found.get("entry"), found.get("files"), git(repo, "rev-parse", "HEAD")
    if parents == found.get("head") and isinstance(entry, dict) and isinstance(files, list):
        if tree == found.get("tree"):
            if all(old.get("commit") != head for old in ledger(run).get(entry["task"], [])):
                keep(run, state, {**entry, "commit": head})
        elif (message.strip() == str(found.get("message")).strip()
              and set(filter(None, git(repo, "diff", "--name-only", "--no-renames", "-z", parents, head).split("\0"))) <= set(files)):
            move_branch(repo, head, parents, files)
            record(run, state, "restore", "ready", entry["task"],
                   reason=f"took back {head[:7]} of an interrupted gate: a commit hook had changed the tested files")
    forget(run)


def passed(state, task, entry):
    sha = entry.get("commit")
    return (entry.get("status") == "pass" and entry.get("exit") == 0 and entry.get("cmd") == task["run"]
            and entry.get("fingerprint") == state.get("fingerprint") and isinstance(sha, str)
            and re.fullmatch("[a-f0-9]{40,64}", sha) and sha != state["base"]
            and is_ancestor(state["repo"], sha) and is_ancestor(state["repo"], state["base"], sha))


def versions(state, task, entries):
    """The passes of a task whose commits are on the branch, oldest first, and the attempts after the last of them."""
    good = [i for i, entry in enumerate(entries) if passed(state, task, entry)]
    return [entries[i] for i in good], entries[good[-1] + 1 if good else 0:]


def reopened(run, task, made) -> str:
    """Why a high-risk task is open again, or "": its review rejects the first version. made is what versions() found.
    A second version gets no further try."""
    return rejection(run, task["id"], made[0]["commit"]) if task.get("risk") == "high" and len(made) == 1 else ""


def rejections(run, state, history) -> dict:
    """What independent reviews had against each high-risk task, oldest first, as {id: [{commit, evidence}]}. The entry of
    a second version names the verdict on the first one, for its own review replaces that file."""
    found = {}
    for task in state["tasks"]:
        if task.get("risk") == "high" and (made := versions(state, task, history.get(task["id"], []))[0]):
            commit, first = made[-1]["commit"], made[-1].get("rejected")
            now = rejection(run, task["id"], commit)
            if said := [*([first] if first else []), *([{"commit": commit, "evidence": now}] if now else [])]:
                found[task["id"]] = said
    return found


def standing(state, history, done) -> dict:
    """The same history, in which the entries of each finished task end with the commit that counts: a review can accept
    it after attempts at a new version have failed."""
    ended = {}
    for task in state["tasks"]:
        entries = history.get(task["id"], [])
        if task["id"] in done and len(entries) > 1 and (later := versions(state, task, entries)[1]):
            ended[task["id"]] = entries[:-len(later)]
    return {**history, **ended}


def task_groups(run, state):
    """The ids per state. Those under incomplete and rejected, which a review has opened again, are also in another list."""
    groups = {"done": [], "failed": [], "parked": [], "skipped": [], "incomplete": [], "rejected": []}
    by = ledger(run) if current_inputs(state) else {}
    for t in state["tasks"]:
        made, later = versions(state, t, by.get(t["id"], []))
        again = reopened(run, t, made)
        if made and not again:
            groups["done"].append(t["id"])
            continue
        fails = sum(e.get("status") == "fail" for e in later)
        if later and all(e.get("result") == "INCOMPLETE" for e in later):
            groups["incomplete"].append(t["id"])
        groups["parked" if fails >= 2 else "failed" if fails else "skipped"].append(t["id"])
        if again and fails < 2:
            groups["rejected"].append(t["id"])
    return groups


def correction(state, history):
    """The ledger entry of the correction after the branch review, provided that its commit is on the branch."""
    entry = history.get(FIX, [{}])[-1]
    return entry if passed(state, {"run": entry.get("cmd")}, entry) else None


def failed_once(history):
    """The first attempt at the correction when it failed and the second one is still open, otherwise None. Only an entry
    that ended the correction says final."""
    entry = history.get(FIX, [{}])[-1]
    return entry if entry.get("status") == "fail" and not entry.get("final") else None


def proofs(run, state, done, review=None):
    history = standing(state, ledger(run), done)
    return proof_report(state, {tid: history[tid] for tid in [*done, *([FIX] if correction(state, history) else [])]}, review or {})


def check_ready(run, state, task, groups, history):
    """Refuse a task that cannot be built or gated now. groups and history are what task_groups and ledger return."""
    tid, tasks = task["id"], {t["id"]: t for t in state["tasks"]}
    if tid in groups["parked"]:
        raise Refuse("retry limit reached for " + tid)
    held = {p.casefold() for other in groups["failed"] + groups["parked"] if other != tid for p in tasks[other]["files"]}
    if held.intersection(p.casefold() for p in task["files"]):
        raise Refuse("task overlaps an unfinished attempt")
    if tid not in groups["rejected"] and groups["rejected"]:
        raise Refuse(f"{groups['rejected'][0]} was rejected by its review; build it again first")
    if pending := pending_reviews(run, state, standing(state, history, groups["done"]), groups["done"]):
        raise Refuse("independent task review required: " + ", ".join(pending))
    if waiting := [dep for dep in task["needs"] if dep not in groups["done"]]:
        raise Refuse(f"{tid} needs a passing commit for {', '.join(waiting)}")


def build_order(state, groups) -> list:
    """The tasks as they are built: one that a review has opened again comes first, the others follow in plan order."""
    return sorted(state["tasks"], key=lambda task: task["id"] not in groups["rejected"])


def next_task(state, groups):
    """The first task in build order that can still be built, or None. A parked task keeps its files to itself and blocks
    whatever needs it."""
    out = set(groups["parked"])
    held = {p.casefold() for task in state["tasks"] if task["id"] in out for p in task["files"]}
    for task in build_order(state, groups):
        if task["id"] in groups["done"]:
            continue
        if task["id"] not in out and not out.intersection(task["needs"]) and not held.intersection(p.casefold() for p in task["files"]):
            return task
        out.add(task["id"])
    return None


def left_behind(history, key="left") -> dict:
    """The files that the commands of the gate left behind, or with kept the edits that it replaced, per task or
    correction, from all of its attempts."""
    found = {tid: sorted({name for entry in entries for name in entry.get(key, [])}) for tid, entries in history.items()}
    return {tid: names for tid, names in found.items() if names}


def patches(run, state, parked) -> dict:
    """The saved edits per parked task or failed correction."""
    return {tid: str(path) for tid in parked if (path := run / "logs" / f"{tid}-parked.patch").is_file()}


def unrecorded(state, history) -> list:
    """Commits between base and HEAD that no passing ledger entry names, oldest first, as "<7 characters> <subject>"."""
    repo, known = state["repo"], {e.get("commit") for entries in history.values() for e in entries if e.get("status") == "pass"}
    if not is_ancestor(repo, state["base"]):
        return []
    lines = git(repo, "log", "--reverse", "--no-show-signature", "--no-color", "--encoding=UTF-8", "--format=%H %s",
                f"{state['base']}..HEAD").split("\n")
    return [f"{sha[:7]} {subject}".strip() for sha, _, subject in (x.partition(" ") for x in lines) if sha and sha not in known]
