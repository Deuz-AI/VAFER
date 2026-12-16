"""Evidence shared by the task gate, review, and read-only run inspection."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import subprocess


def record(run, state, action, result, task=None, actor=None, created=False):
    """Use a fixed schema. No environment, command strings, test output or file contents."""
    event = dict(time=datetime.now(timezone.utc).isoformat(), action=action, task=task, result=result,
                 actor=actor or "vafer:build", repo=state["repo"], path=str(run.resolve()),
                 base=state["base"], branch=state["branch"], workspace="in-place", created=created,
                 reason="approved plan in current checkout", version=state.get("version", "unknown"))
    with (run / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def pending_reviews(run, state, history, done):
    pending = []
    for task in state["tasks"]:
        tid = task["id"]
        if tid not in done or task.get("risk") != "high":
            continue
        try:
            review = json.loads((run / f"logs/{tid}-review.json").read_text(encoding="utf-8-sig"))
            for suffix in ("-red.log", ".log"):
                with (run / f"logs/{tid}{suffix}").open("rb") as stream:
                    if not any(line.strip() for line in stream):
                        review = None
                        break
        except (OSError, ValueError):
            review = None
        if not (isinstance(review, dict) and review.get("task") == tid
                and review.get("commit") == history[tid][-1]["commit"]
                and review.get("independent") is True and review.get("met") is True
                and all(isinstance(review.get(k), str) and review[k].strip() for k in ("reviewer", "evidence", "red"))
                and review["reviewer"].strip().lower() not in ("self", "implementer", "same-session")):
            pending.append(tid)
    return pending


def payload(repo, files, dirty, head):
    """Only one writer in this checkout. Reject other inputs and changes made during testing."""
    if stray := sorted(set(dirty) - set(files)):
        raise ValueError("unrelated edits prevent an isolated test: " + ", ".join(stray[:10]))
    root = Path(repo).resolve()
    snapshot = {}
    for name in files:
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink() or path.is_dir():
            raise ValueError("expected a project file: " + name)
        if not path.exists():
            snapshot[name] = None
            continue
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        snapshot[name] = (path.stat().st_mode, digest.digest())
    return head, snapshot


def inspect_run(run):
    """An interruption may leave the branch switched. Inspect without calling start/status."""
    from vafer_workspace import output_dir
    state = json.loads((run / "run.json").read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or not isinstance(state.get("repo"), str):
        raise ValueError("invalid run record")
    repo = state["repo"]
    output_dir(repo, run)

    def git(*args):
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=off", *args],
                                cwd=repo, capture_output=True, encoding="utf-8", errors="replace")
        if result.returncode:
            raise ValueError("cannot inspect current checkout")
        return result.stdout

    events, malformed = [], 0
    path = run / "events.jsonl"
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else ():
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError
            events.append(event)
        except ValueError:
            malformed += 1
    status = git("status", "--porcelain=v1", "-z", "--ignored", "--untracked-files=normal").split("\0")
    return 0, dict(ok=True, workspace="in-place", branch=git("branch", "--show-current").strip(),
                   path=str(run.resolve()), base=state.get("base"), head=git("rev-parse", "HEAD").strip(),
                   dirty=[x[3:] for x in status if x and not x.startswith("!!")],
                   ignored=[x[3:] for x in status if x.startswith("!!")],
                   worktrees=[x[9:] for x in git("worktree", "list", "--porcelain", "-z").split("\0")
                              if x.startswith("worktree ")], events=events, unreadable=malformed,
                   origin="recorded" if events else "unknown", disposition="keep")
