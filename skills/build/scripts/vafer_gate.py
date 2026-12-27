"""Gate one task: run its test with and without its change, commit its files and record the attempt."""
from __future__ import annotations

from pathlib import Path
import json
import os
import shutil

from vafer_delivery import changed, git, git_run, payload, record
from vafer_plan import read_text
from vafer_proof import check, park, patient
from vafer_run import Refuse, branch_of, check_ready, current_inputs, ledger, load, task_groups
from vafer_verify import run_cmd, test_result

TAIL = 30


def cmd_gate(run: Path, ids: list, timeout: int, blocked=(), reason=""):
    state = load(run)
    tasks = {t["id"]: t for t in state["tasks"]}
    ids = list(ids or blocked)
    unknown = [i for i in ids if i not in tasks]
    if unknown or not ids:
        raise Refuse(f"unknown task ids: {', '.join(unknown) or '(none given)'}")
    if len(ids) != 1:
        raise Refuse("gate one task at a time in this checkout")
    if set(blocked) - set(ids):
        raise Refuse("blocked tasks must be in --tasks")
    if reason and not blocked:
        raise Refuse("--reason belongs to --blocked")
    tid, history, groups = ids[0], ledger(run), task_groups(run, state)
    if tid in groups["done"]:
        if changed(state["repo"]):
            raise Refuse("completed task has new edits")
        return answer(state, tasks[tid], history[tid][-1])
    check_ready(run, state, tasks[tid], groups, history)
    return answer(state, tasks[tid], attempt(run, state, tasks[tid], timeout, blocked_reason(reason) if blocked else "",
                                             last=tid in groups["failed"]))


def blocked_reason(reason) -> str:
    return ": ".join(filter(None, ["implementer blocked", " ".join(reason.split())]))


def answer(state, task, entry):
    """What gate prints for one recorded attempt."""
    ids, good = [task["id"]], entry["status"] != "fail"
    return (0 if good else 1), {"ok": good, "results": [entry], "failed": [] if good else ids,
                                "passed": ids if entry["status"] == "pass" else [],
                                "stray": sorted(set(changed(state["repo"])) - set(task["files"]))}


def keep(run, state, entry):
    """Write one attempt into the ledger."""
    with open(run / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    record(run, state, "gate", entry["result"], entry["task"])


def attempt(run, state, task, timeout, blocked, last, more=None) -> dict:
    """Make and record one attempt. blocked is the reason when nothing can be tested, more what else the ledger keeps.
    When the last attempt fails, the task's edits move into a patch before the ledger says so: a gate killed in between
    can simply run again."""
    log = run / "logs" / f"{task['id']}.log"
    commit = proof = None
    if blocked:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("Implementer blocked. No test or commit attempted.\n", encoding="utf-8")
        code, seconds, outcome, reason = None, 0, "FAIL", blocked
    else:
        before = snapshot(state, task)
        code, seconds = run_cmd(task["run"], state["repo"], log, timeout)
        outcome = test_result(log, code)
        reason = ("no tests discovered" if outcome == "INCOMPLETE" else "timeout" if code is None else f"exit {code}")
        if outcome == "PASS":
            commit, reason, proof = prove_and_commit(run, state, task, timeout, log, before, seconds)
    patch = ""
    if last and not commit:
        try:
            patch = park(state["repo"], run, task)
        except (OSError, ValueError, LookupError) as exc:
            reason += f"; its edits could not be moved aside: {exc}"
    entry = {"task": task["id"], "status": "pass" if commit else "fail",
             "result": outcome if commit or outcome == "INCOMPLETE" else "FAIL", "commit": commit, "cmd": task["run"],
             "exit": code, "seconds": seconds, "fingerprint": state["fingerprint"],
             **({"proof": proof} if proof else {}), **({"reason": reason} if reason else {}), **(more or {})}
    keep(run, state, entry)
    return {**entry, "log": str(log), **({"patch": patch} if patch else {}),
            **({} if commit else {"tail": "\n".join(read_text(log).splitlines()[-TAIL:])})}


def snapshot(state, task):
    repo = state["repo"]
    if not current_inputs(state) or branch_of(repo) != state["branch"]:
        raise Refuse("inputs or branch changed during gate")
    return payload(repo, task["files"], changed(repo), git(repo, "rev-parse", "HEAD"))


def prove_and_commit(run, state, task, timeout, log, before, seconds):
    """After a test that passed. Returns (commit, reason, proof); there is a reason when there is no commit."""
    repo = state["repo"]
    if before != snapshot(state, task):
        raise Refuse("task files or HEAD changed during test")
    now = set(changed(repo))
    mine = [f for f in task["files"] if f in now]
    proof = check(repo, run, task, seconds, timeout) if mine else None
    if before != snapshot(state, task):
        raise Refuse("task files or HEAD changed during the run without the change")
    if not mine:
        return None, "the Run line passed but no declared file changed", None
    if proof["result"] == "vacuous":
        return None, proof["reason"], proof
    return *commit_files(repo, mine, f"{task['id']}: {task['title']}", log), proof


def commit_files(repo, files, message, log):
    """Commit exactly these files. Returns (commit, reason), one of them None. Without a commit the index is again
    what it was before, so a refusing hook leaves nothing staged."""
    head, index, tested = git(repo, "rev-parse", "HEAD"), Path(repo, git(repo, "rev-parse", "--git-path", "index")), None
    kept = index.with_name("index.vafer")
    shutil.copy2(index, kept)  # with its time, by which git tells which files it has to read again
    try:
        steps = [git_run(repo, "add", "--", *files)]
        if not steps[0].returncode:
            tested = git(repo, "write-tree")
            steps.append(git_run(repo, "commit", "-q", "--only", "-m", message, "--", *files))
    finally:
        if git(repo, "rev-parse", "HEAD") == head:
            patient(lambda: os.replace(kept, index))
        else:
            patient(kept.unlink)
    with open(log, "ab") as fh:
        fh.write(b"".join(p.stdout + p.stderr for p in steps))
    if any(p.returncode for p in steps):
        return None, "git add or commit failed; see the log"
    if git(repo, "rev-parse", "HEAD^{tree}") != tested:
        return None, "commit hook changed tested files; inspect HEAD before retry"
    return git(repo, "rev-parse", "HEAD"), None
