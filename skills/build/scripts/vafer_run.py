"""The state of a Build run, read from run.json, the ledger and git. Used by every command."""
from __future__ import annotations

from pathlib import Path
import json
import re

from vafer_delivery import git, git_run, pending_reviews
from vafer_plan import fingerprint, read_text
from vafer_proof import proof_report, restore
from vafer_verify import read_record
from vafer_workspace import FIX, output_dir


class Refuse(Exception):
    """A refusal or bad input: exit 2 with {"ok": false, "error": ...}."""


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


def load(run: Path, *, reporting=False) -> dict:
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
    if not reporting and not current_inputs(state):
        raise Refuse("plan or spec changed or unverified, start a new run")
    return state


def ledger(run: Path) -> dict:
    """Ledger entries per task, oldest first; a torn line is skipped."""
    by, path = {}, run / "ledger.jsonl"
    for line in read_text(path).splitlines() if path.is_file() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and isinstance(entry.get("task"), str):
            by.setdefault(entry["task"], []).append(entry)
    return by


def passed(state, task, entry):
    sha = entry.get("commit")
    return (entry.get("status") == "pass" and entry.get("exit") == 0 and entry.get("cmd") == task["run"]
            and entry.get("fingerprint") == state.get("fingerprint") and isinstance(sha, str)
            and re.fullmatch("[a-f0-9]{40,64}", sha) and sha != state["base"]
            and is_ancestor(state["repo"], sha) and is_ancestor(state["repo"], state["base"], sha))


def task_groups(run, state):
    groups = {"done": [], "failed": [], "parked": [], "skipped": [], "incomplete": []}
    by = ledger(run) if current_inputs(state) else {}
    for t in state["tasks"]:
        entries = by.get(t["id"], [])
        fails = sum(e.get("status") == "fail" for e in entries)
        if entries and all(e.get("result") == "INCOMPLETE" for e in entries):
            groups["incomplete"].append(t["id"])
        if entries and passed(state, t, entries[-1]):
            groups["done"].append(t["id"])
        else:
            groups["parked" if fails >= 2 else "failed" if fails else "skipped"].append(t["id"])
    return groups


def correction(state, history):
    """The ledger entry of the correction after the branch review, provided that its commit is on the branch."""
    entry = history.get(FIX, [{}])[-1]
    return entry if passed(state, {"run": entry.get("cmd")}, entry) else None


def proofs(run, state, done, review=None):
    history = ledger(run)
    return proof_report(state, {tid: history[tid] for tid in [*done, *([FIX] if correction(state, history) else [])]}, review or {})


def check_ready(run, state, task, groups, history):
    """Refuse a task that cannot be built or gated now. groups and history are what task_groups and ledger return."""
    tid, tasks = task["id"], {t["id"]: t for t in state["tasks"]}
    if tid in groups["parked"]:
        raise Refuse("retry limit reached for " + tid)
    held = {p.casefold() for other in groups["failed"] + groups["parked"] if other != tid for p in tasks[other]["files"]}
    if held.intersection(p.casefold() for p in task["files"]):
        raise Refuse("task overlaps an unfinished attempt")
    if pending := pending_reviews(run, state, history, groups["done"]):
        raise Refuse("independent task review required: " + ", ".join(pending))
    if waiting := [dep for dep in task["needs"] if dep not in groups["done"]]:
        raise Refuse(f"{tid} needs a passing commit for {', '.join(waiting)}")


def next_task(state, groups):
    """The first task in plan order that can still be built, or None. A parked task keeps its files to itself and blocks
    whatever needs it."""
    out = set(groups["parked"])
    held = {p.casefold() for task in state["tasks"] if task["id"] in out for p in task["files"]}
    for task in state["tasks"]:
        if task["id"] in groups["done"]:
            continue
        if task["id"] not in out and not out.intersection(task["needs"]) and not held.intersection(p.casefold() for p in task["files"]):
            return task
        out.add(task["id"])
    return None


def left_behind(history) -> dict:
    """The files that the commands of the gate left behind, per task or correction, from all of its attempts."""
    found = {tid: sorted({name for entry in entries for name in entry.get("left", [])}) for tid, entries in history.items()}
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
