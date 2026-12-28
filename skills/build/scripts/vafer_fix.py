"""The review of a finished branch: its findings, the points it left open and the one correction that may follow (R1)."""
from __future__ import annotations

from pathlib import Path
import re

from vafer_delivery import DIFF, changed, declared, git, has_text
from vafer_gate import answer, attempt, blocked_reason, check_message, made_meanwhile
from vafer_lock import Refuse
from vafer_plan import criterion_texts, norm_path, read_text
from vafer_run import checkout, correction, failed_once, is_ancestor, keep, ledger, load, task_groups
from vafer_verify import judged, on_commit_alone, read_record, review_state, suite_state
from vafer_workspace import FIX, prepare_output

TITLE = "Fix review findings"
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
RANK = {"low": 1, "medium": 2, "high": 3}


def hunks(repo, base: str) -> dict:
    """New-side line ranges per file of base..HEAD, as the reviewer saw them in diff.patch."""
    out, cur = {}, None
    for line in (git(repo, *DIFF, f"{base}..HEAD") if is_ancestor(repo, base) else "").splitlines():
        if line.startswith("+++ "):
            name = line[4:].rstrip("\t")
            cur = name[2:] if name.startswith("b/") else None
        elif (m := HUNK.match(line)) and cur:
            start, count = int(m[1]), int(m[2] if m[2] is not None else 1)
            out.setdefault(cur, []).append((start, start + count - 1))
    return out


def review_findings(review: dict, repo: str, ranges: dict):
    kept, dropped = {}, 0
    for f in review.get("findings") if isinstance(review.get("findings"), list) else []:
        f = f if isinstance(f, dict) else {}  # a finding that is not an object has no place: dropped
        name = norm_path(str(f.get("file", "")))
        if "\0" in name:
            dropped += 1
            continue
        if Path(name).is_absolute() and Path(name).resolve().is_relative_to(repo):
            name = Path(name).resolve().relative_to(repo).as_posix()
        m = re.match(r"\s*(\d+)", str(f.get("line", "")))
        if not m or not any(a <= int(m[1]) <= b for a, b in ranges.get(name, [])):
            dropped += 1
            continue
        one = kept.setdefault((name, int(m[1])), {**f, "file": name, "line": int(m[1]), "merged": 0})
        one["merged"] += 1
        if RANK.get(str(f.get("severity")), 0) > RANK.get(str(one.get("severity")), 0):
            one.update(severity=f["severity"], claim=f.get("claim"), evidence=f.get("evidence"))
    return list(kept.values()), dropped, review.get("declined") or []


def point(*parts) -> str:
    """One open point on one line."""
    return " · ".join(filter(None, (" ".join(str(part or "").split()) for part in parts)))


def open_points(state, head, groups, history, suite, review, dropped):
    """What the one correction has to solve, as one line per point, and why there is nothing to solve when it is empty.
    Uncommitted files do not matter here: the correction itself is one while it is being written."""
    if history.get(FIX) and not failed_once(history):
        return [], "the one correction of this run was used"
    tasks = {t["id"]: t for t in state["tasks"]}
    if waiting := [tid for tid in tasks if tid not in groups["done"]]:
        return [], f"{', '.join(waiting)} without a passing commit"
    if (reviewed := review_state(review, head, dropped)) != "current":
        return [], f"the branch review is {reviewed}"
    points = [point(f["severity"], f"{f['file']}:{f['line']}", f["claim"], f["evidence"])
              for f in sorted(review["findings"], key=lambda f: -RANK[f["severity"]]) if f["severity"] != "low"]
    said = lambda field, key: review[field][key].get("evidence")  # noqa: E731
    texts = criterion_texts(read_text(state["spec"])) if state.get("spec") else {}
    points += [point(f"{ac} is not met: {texts.get(ac, '')}", said("criteria", ac))
               for ac in judged(review.get("criteria", {}), state.get("criteria", []))[1]]
    points += [point(f"The test of {tid} {tasks[tid]['title']} is not good enough", said("proof", tid))
               for tid in judged(review.get("proof", {}), tasks)[1]]
    if suite_failed(state, head, suite):
        points.append(point(f"The suite failed: {state['suite']}", suite.get("last_line"), suite.get("log")))
    return points, "" if points else "the branch review left no point open"


def suite_failed(state, head, suite) -> bool:
    """The suite failed on this commit, and no uncommitted file can be the cause."""
    return suite_state(state, head, suite) == "fail" and on_commit_alone(suite)


def to_solve(run, state) -> list:
    """The open points, for the commands that need some."""
    repo, review = state["repo"], read_record(run / "review.json")
    dropped = review_findings(review, repo, hunks(repo, state["base"]))[1]
    points, reason = open_points(state, git(repo, "rev-parse", "HEAD"), task_groups(run, state), ledger(run),
                                 read_record(run / "suite.json"), review, dropped)
    if not points:
        raise Refuse(f"nothing to fix: {reason}")
    return points


def cut_off(run, state, files) -> bool:
    """These changed files can be a correction that was cut off, before or after its first attempt."""
    try:
        return set(files) <= set(declared(state)) and bool(to_solve(run, state))
    except Refuse:
        return False


def edited(state) -> list:
    """The changed files. All of them have to belong to a task."""
    dirty = sorted(set(changed(state["repo"])))
    if stray := [name for name in dirty if name not in declared(state)]:
        raise Refuse("no task declares these changed files: " + ", ".join(stray[:10]))
    return dirty


def notes(run) -> Path:
    return run / f"logs/{FIX}-notes.md"


def cmd_fix(run: Path, timeout: int, exempt=None, blocked=False, reason="", message=None):
    """gate --fix: test, prove and commit the correction like a task. A first failure leaves the edits in the tree, a second one
    or --blocked ends the correction."""
    if reason and not blocked:
        raise Refuse("--reason belongs to --blocked")
    if exempt is not None and (blocked or not re.search(r"\w", exempt)):
        raise Refuse("--exempt needs a reason, and a correction to commit")
    check_message(message, blocked, fix=True)
    seen = ledger(run)
    with checkout(run, timeout):
        return gate_fix(run, timeout, exempt, blocked, reason, message, seen)


def gate_fix(run, timeout, exempt, blocked, reason, message, seen):
    """seen is the ledger as it was before this command waited for the checkout."""
    state = load(run)
    history, task = ledger(run), {"id": FIX, "title": TITLE, "files": declared(state), "message": message}
    first = failed_once(history)
    if (late := made_meanwhile(FIX, seen, history)) and not (blocked and first):
        return answer(run, state, task, late)
    if history.get(FIX) and not first:
        entry = history[FIX][-1]
        gone = entry["status"] == "pass" and not correction(state, history)
        if gone or not blocked and (entry["status"] == "fail" or changed(state["repo"])):
            raise Refuse(f"the one correction of this run was used, it ended with {entry['status']}")
        return answer(run, state, task, entry)
    points = first.get("points", []) if blocked and first else to_solve(run, state)
    head = git(state["repo"], "rev-parse", "HEAD")
    prepare_output(run, tasks=[task])  # a run started by an older version does not ignore the new records yet
    more, why = {"head": head, "points": points}, blocked_reason(reason) if blocked else ""
    if blocked and first:  # the reason to show is that of the attempt that was made
        task["run"] = first.get("cmd", "")
        return answer(run, state, task, attempt(run, state, task, timeout, why, last=True, more={**more, "closed": why}, after=first))
    dirty = [] if blocked else edited(state)
    if not blocked and not dirty:
        if (run / f"logs/{FIX}-parked.patch").is_file():
            why = "the gate ended while it moved a failed correction aside"
        elif has_text(notes(run)):
            entry = {"task": FIX, "status": "rejected", "result": "REJECTED", "commit": None, "cmd": "", "exit": None, "seconds": 0,
                     "fingerprint": state["fingerprint"], "reason": f"every point was rejected in logs/{FIX}-notes.md", **more}
            keep(run, state, entry)
            return answer(run, state, task, entry)
        else:
            raise Refuse(f"no file changed, and logs/{FIX}-notes.md does not say why")
    suite = read_record(run / "suite.json")
    failed = suite_failed(state, head, suite)
    lines = list(dict.fromkeys(t["run"] for t in state["tasks"] if set(t["files"]).intersection(dirty)))
    task["lines"] = [state["suite"]] if failed else lines  # each one is meant to start in the working tree
    task["run"] = " && ".join(task["lines"])
    if exempt is not None:
        task["known"] = {"result": "weak", "reason": " ".join(exempt.split())}
    elif failed:
        task["known"] = {"result": "proven", "reason": f"the suite failed at {head[:7]}",
                         "exit": suite.get("exit"), "seconds": suite.get("seconds")}
    return answer(run, state, task, attempt(run, state, task, timeout, why, last=bool(first or why), more=more))
