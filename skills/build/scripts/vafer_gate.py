"""Gate one task: run its test with and without its change, commit its files and record the attempt."""
from __future__ import annotations

from pathlib import Path
import os
import shutil

from vafer_delivery import changed, few, git, git_run, ignored, listed, owning_up, payload, survey, tidy
from vafer_lock import Refuse, await_index, git_file
from vafer_plan import read_text
from vafer_proof import check, exchange, move_branch, note_kept, on_disk, park, unstage
from vafer_run import (announce, branch_of, check_ready, checkout, current_inputs, forget, keep, ledger, load, rejections,
                       standing, task_groups)
from vafer_verify import TAIL, patient, run_cmd, test_result


def cmd_gate(run: Path, ids: list, timeout: int, blocked=(), reason="", message=None):
    check_message(message, blocked)
    seen = ledger(run)
    with checkout(run, timeout):
        return gate_task(run, list(ids or blocked), timeout, blocked, reason, message, seen)


def gate_task(run, ids, timeout, blocked, reason, message, seen):
    """seen is the ledger as it was before this command waited for the checkout."""
    state = load(run)
    tasks = {t["id"]: t for t in state["tasks"]}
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
    if late := made_meanwhile(tid, seen, history):
        return answer(run, state, tasks[tid], late)
    if tid in groups["done"]:
        if changed(state["repo"]):
            raise Refuse("completed task has new edits")
        return answer(run, state, tasks[tid], standing(state, history, [tid])[tid][-1])
    check_ready(run, state, tasks[tid], groups, history)
    more = {"rejected": rejections(run, state, history)[tid][-1]} if tid in groups["rejected"] else None
    return answer(run, state, tasks[tid], attempt(run, state, {**tasks[tid], "message": message}, timeout,
                                                  blocked_reason(reason) if blocked else "", last=tid in groups["failed"], more=more))


def made_meanwhile(tid, seen, history):
    """The last entry of this task when there are more than before the wait: another gate made the attempt."""
    entries = history.get(tid, [])
    return entries[-1] if len(entries) > len(seen.get(tid, [])) else None


def check_message(message, blocked, fix=False):
    if not blocked and message and len(message.splitlines()) > 1:
        raise Refuse("--message takes one line. Lines for the end of every commit belong to start --trailer; " + (
            "start takes none while the correction has edits, so give one line now: the commit ends with those the run already has"
            if fix else "run start again with it, which accepts the edits of the next task"))
    if message is not None and (blocked or not message.strip() or message.splitlines() != [message]):
        raise Refuse("--message needs one line of text, and a commit to make")


def blocked_reason(reason) -> str:
    return ": ".join(filter(None, ["implementer blocked", " ".join(reason.split())]))


def answer(run, state, task, entry):
    """What gate prints for one recorded attempt, whether it has just been made or not."""
    ids, good = [task["id"]], entry["status"] != "fail"
    log, patch = (run / "logs" / f"{task['id']}{suffix}" for suffix in (".log", "-parked.patch"))
    more = {"log": str(log)} if log.is_file() else {}
    if not good:
        more.update({"patch": str(patch)} if patch.is_file() else {})
        more["tail"] = "\n".join(read_text(log).splitlines()[-TAIL:]) if more.get("log") else ""
    return (0 if good else 1), {"ok": good, "results": [{**{k: v for k, v in entry.items() if k not in ("left", "kept")}, **more}],
                                "failed": [] if good else ids, "passed": ids if entry["status"] == "pass" else [],
                                "left": few(entry.get("left", [])), "kept": entry.get("kept", []),
                                "stray": sorted(set(changed(state["repo"])) - set(() if entry.get("final") else task["files"]))}


def attempt(run, state, task, timeout, blocked, last, more=None, after=None) -> dict:
    """Make one attempt and return its ledger entry. An attempt that ends in a refusal names what it has moved."""
    trace = {"left": [], "kept": []}
    with owning_up(run, task["id"], trace):
        return try_task(run, state, task, timeout, blocked, last, more, trace, after)


def try_task(run, state, task, timeout, blocked, last, more, trace, after):
    """blocked is the reason when nothing can be tested, more what else the ledger keeps. trace takes the files that the
    commands of this attempt leave behind, which are moved out of the tree at once, and the edits that it replaces.
    after is an earlier failed attempt that this one only closes: its result, reason and log stay.
    When the last attempt fails, the task's edits move into a patch before the ledger says so: a gate killed in between
    can simply run again."""
    log = run / "logs" / f"{task['id']}.log"
    commit = proof = None
    await_index(state["repo"])

    def entry(good, commit=None, reason="", proof=None):
        return {"task": task["id"], "status": "pass" if good else "fail",
                "result": outcome if good or outcome == "INCOMPLETE" else "FAIL", "commit": commit, "cmd": task["run"],
                "exit": code, "seconds": seconds, "fingerprint": state["fingerprint"],
                **({"proof": proof} if proof else {}), **({"reason": reason} if reason else {}),
                **({"final": True} if last and not good else {}),
                **{key: sorted(set(found)) for key, found in trace.items() if found}, **(more or {})}
    if after:
        code, seconds, outcome, reason, proof = (after.get(key) for key in ("exit", "seconds", "result", "reason", "proof"))
    elif blocked:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("Implementer blocked. No test or commit attempted.\n", encoding="utf-8")
        code, seconds, outcome, reason = None, 0, "FAIL", blocked
    else:
        before = snapshot(state, task)
        code, seconds, ignoring = run_test(run, state, task, log, timeout, trace)
        outcome = test_result(log, code)
        reason = ("no tests discovered" if outcome == "INCOMPLETE" else "timeout" if code is None else f"exit {code}")
        if outcome == "PASS":
            try:
                commit, reason, proof = prove_and_commit(run, state, task, timeout, log, before, seconds, ignoring, trace,
                                                         lambda proof: entry(True, proof=proof))
            except Exception:
                if git(state["repo"], "rev-parse", "HEAD") == before[0]:  # otherwise the next command looks at the commit
                    forget(run)
                raise
    if last and not commit:
        await_index(state["repo"])  # a lock costs no attempt, and the edits stay for the next try
        try:
            park(state["repo"], run, task, trace["kept"])
        except (OSError, ValueError, LookupError) as exc:
            reason += f"; its edits could not be moved aside: {exc}"
    made = entry(bool(commit), commit, reason, proof)
    keep(run, state, made)
    return made


def run_test(run, state, task, log, timeout, trace):
    """Run the command of the task and move what it leaves behind. Returns its exit code, its seconds and the .gitignore
    files that it changed."""
    seen = survey(state["repo"])
    code, seconds = run_cmd(task.get("lines") or task["run"], state["repo"], log, timeout)
    return code, seconds, tidy(state["repo"], run, task["id"], seen, trace["left"], task["files"])


def snapshot(state, task, ignoring=()):
    repo = state["repo"]
    if not current_inputs(state) or branch_of(repo) != state["branch"]:
        raise Refuse("inputs or branch changed during gate")
    return payload(repo, task["files"], changed(repo), git(repo, "rev-parse", "HEAD"), ignoring)


def hold(state, task, before, when, ignoring=()):
    """Refuse when the files of the task or HEAD are not as they were, with the names of these files."""
    now = snapshot(state, task, ignoring)
    if now != before:
        names = [name for name in dict.fromkeys(task["files"]) if now[1][name] != before[1][name]]
        raise Refuse(f"task files or HEAD changed {when}" + (": " + listed(names) if names else ""))


def prove_and_commit(run, state, task, timeout, log, before, seconds, ignoring, trace, entry):
    """After a test that passed. Returns (commit, reason, proof); there is a reason when there is no commit.
    entry makes the ledger entry of a pass from its proof."""
    repo = state["repo"]
    hold(state, task, before, "during test", ignoring)
    now = set(changed(repo))
    mine = [f for f in task["files"] if f in now]
    if hidden := [f for f in ignored(repo, task["files"]) if Path(repo, f).exists()]:
        return None, "git ignores these declared files, so the commit would lack them: " + ", ".join(hidden), None
    proof = check(repo, run, task, seconds, timeout, trace) if mine else None
    hold(state, task, before, "during the run without the change")
    if not mine:
        return None, "the Run line passed but no declared file changed", None
    if proof["result"] == "vacuous":
        return None, proof["reason"], proof
    return *commit_task(run, state, task, timeout, log, before, trace, lambda: entry(proof)), proof


def commit_task(run, state, task, timeout, log, before, trace, entry):
    """Commit the task's changed files. Returns (commit, reason), one of them None. A hook may rewrite them once, as a
    formatter does, whether it stages them, refuses the commit or does neither: then the test has to pass on what the hook
    wrote. Until it has, the branch stays where it was and the edits stay in the tree, so a gate killed in between can
    simply run again. What a hook rewrites after that without a change to the commit gets its tested version back, also
    when the hook changes files outside the task. A new file of its own is moved aside."""
    repo, names, head = state["repo"], list(dict.fromkeys(task["files"])), before[0]
    message = (task.get("message") or f"{task['id']}: {task['title']}").rstrip()  # as git stores it
    if state.get("trailers"):
        message += "\n\n" + "\n".join(state["trailers"])

    def ready(tree):
        hold(state, task, before, "between the test and the commit")
        announce(run, state, entry(), names, head, tree, message)
    for last in (False, True):
        now, tested, seen = set(changed(repo)), {name: on_disk(Path(repo, name)) for name in names}, survey(repo)
        made, reason = commit_files(repo, [f for f in names if f in now], message, log, ready)
        foreign = not made and set(changed(repo)) - set(names)  # a hook that refuses over a file of its own is no formatter
        own = made and not set(filter(None, git(repo, "diff", "--name-only", "--no-renames", "-z", head, made).split("\0"))) - set(names)
        try:
            tidy(repo, run, task["id"], seen, trace["left"], names)
            now = set(changed(repo))
            unstaged = (bool(made) and not reason and not last and bool(now) and now <= set(names)  # rewritten on disk alone
                        and any(on_disk(Path(repo, name)) != version for name, version in tested.items()))
            if made and not reason and not unstaged:
                put_tested(repo, run, task, tested, seen[0], trace["kept"])
                return made, None
        except (OSError, ValueError):
            if own:  # without its record the commit would block the next try
                move_branch(repo, made, head, names)
            raise
        if made:
            if not own:
                return None, reason
            unstage(repo, names)
            same = unstaged or not set(changed(repo)).intersection(names)
            move_branch(repo, made, head, names)
            reason = "a commit hook changed the tested files"
            if not same:
                return None, reason + " in the commit alone"
        if last or foreign or set(changed(repo)) - set(names) or (rewritten := snapshot(state, task)) == before:
            return None, reason
        code, _, ignoring = run_test(run, state, task, log, timeout, trace)
        if test_result(log, code) != "PASS":
            return None, "the test does not pass on the files as a commit hook rewrote them: " + ("timeout" if code is None else f"exit {code}")
        hold(state, task, rewritten, "during test", ignoring)
        before = rewritten
        if made and not unstaged:
            announce(run, state, entry(), names, head, git(repo, "rev-parse", made + "^{tree}"), message)
            move_branch(repo, head, made, names)
            return made, None


def put_tested(repo, run, task, tested, stay, kept):
    """Give the files back the versions that were tested, where they differ from them. Nobody can tell what a hook wrote
    from an edit of the user, so the other content is kept."""
    found = []
    try:
        for name, version in tested.items():
            exchange(repo, name, version, (), stay, found)
    finally:
        note_kept(run, task["id"], found, kept)


def commit_files(repo, files, message, log, ready=None):
    """Commit exactly these files. Returns (commit, reason): both when a hook changed what was tested, otherwise one of
    them is None. Without a commit the index is again what it was before, so a refusing hook leaves nothing staged.
    ready gets the tree that is about to be committed and may refuse it."""
    await_index(repo)
    head, index, tested = git(repo, "rev-parse", "HEAD"), git_file(repo, "index"), None
    kept = index.with_name("index.vafer")
    shutil.copy2(index, kept)  # with its time, by which git tells which files it has to read again
    try:
        unstage(repo, files)  # git add refuses the name of a file whose deletion is staged already
        now = set(changed(repo))
        if not (files := [name for name in files if name in now]):
            return None, "no declared file differs from HEAD"
        exact = [":(literal)" + name for name in files]  # a setting for all of git would reach the user's hooks too
        steps = [git_run(repo, "add", "--", *exact)]
        if not steps[0].returncode:
            tested = git(repo, "write-tree")
            if ready:
                ready(tested)
            steps.append(git_run(repo, "commit", "-q", "--only", "-m", message, "--", *exact))
    finally:
        if git(repo, "rev-parse", "HEAD") == head:
            patient(lambda: os.replace(kept, index))
        else:
            patient(kept.unlink)
    with open(log, "ab") as fh:
        fh.write(b"".join(p.stdout + p.stderr for p in steps))
    if any(p.returncode for p in steps):
        if b"index.lock" in steps[-1].stderr:  # another git process came first
            raise Refuse(f"git could not lock its index, see {log}; run this command again")
        return None, "git add or commit failed; see the log"
    same = git(repo, "rev-parse", "HEAD^{tree}") == tested
    return git(repo, "rev-parse", "HEAD"), None if same else "commit hook changed tested files; inspect HEAD before retry"
