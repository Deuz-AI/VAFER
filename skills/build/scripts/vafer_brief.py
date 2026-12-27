"""Print the instructions for one role of a Build run: implement, check, review or fix. The texts are in ../briefs."""
from __future__ import annotations

from pathlib import Path
import re

from vafer_delivery import at_work, changed, declared, few, git, has_text, record
from vafer_fix import TITLE, edited, notes, to_solve
from vafer_lock import Refuse
from vafer_plan import criterion_texts, read_text
from vafer_run import check_ready, command, correction, current_inputs, failed_once, ledger, left_behind, load, proofs, task_groups
from vafer_workspace import FIX, output_dir, prepare_output

BRIEFS = Path(__file__).resolve().parents[1] / "briefs"
FIELD = re.compile(r"\{\{(\w+)\}\}")


def render(name, values) -> str:
    """Fill in briefs/<name>.md. A line with an empty value is left out. No value is searched for placeholders."""
    lines = []
    for line in read_text(BRIEFS / f"{name}.md").splitlines():
        fields = FIELD.findall(line)
        if unknown := [field for field in fields if field not in values]:
            raise ValueError(f"{name}.md asks for an unknown value: {', '.join(unknown)}")
        if not all(values[field] for field in fields) or not line and lines and not lines[-1]:
            continue  # the second blank line around a line that was left out goes too
        lines.append(FIELD.sub(lambda found: values[found[1]], line))
    return "\n".join(lines).strip("\n")


def place(path) -> str:
    """A path as every shell and file tool takes it."""
    return Path(path).as_posix() if path else ""


def bullets(lines) -> str:
    return "".join(f"\n- {line}" for line in lines)


def second(run, tid, failed, debug="") -> str:
    """The part of a brief for a second attempt. debug is the file for the cause, if it has one of its own."""
    return render("retry", {"reason": failed.get("reason") or "no reason recorded", "log": place(run / f"logs/{tid}.log"),
                            "debug": debug})


def implement(run, state, task, shared):
    tid, groups, history = task["id"], task_groups(run, state), ledger(run)
    if tid in groups["done"]:
        raise Refuse(f"{tid} is done, commit {history[tid][-1]['commit'][:7]}")
    check_ready(run, state, task, groups, history)
    if other := sorted(set(changed(state["repo"])) - set(task["files"])):
        raise Refuse(f"{tid} does not declare these changed files: " + ", ".join(other[:10]))
    retry = second(run, tid, history[tid][-1], place(run / f"logs/{tid}-debug.md")) if tid in groups["failed"] else ""
    return "implement", {
        **shared, "goal": state.get("goal", ""), "consumes": "; ".join(task.get("consumes", [])),
        "produces": "; ".join(task.get("produces", [])), "run_line": task["run"], "retry": retry,
        "gate": command(state, run, "gate", f"--tasks {tid}"),
        "blocked": command(state, run, "gate", f'--blocked {tid} --reason "<sentence>"')}


def check(run, state, task, shared):
    tid = task["id"]
    if task.get("risk") != "high":
        raise Refuse(f"{tid} is not a high-risk task, the branch review covers it")
    if tid not in task_groups(run, state)["done"]:
        raise Refuse(f"{tid} has no passing commit to review")
    entry = ledger(run)[tid][-1]
    proof = entry.get("proof") or {}
    exempt = proof.get("reason", "") if proof.get("result") == "exempt" else ""
    logs = {key: run / f"logs/{tid}{suffix}.log" for key, suffix in
            (("log", ""), ("removed", "-removed"), ("emptied", "-emptied"))}
    return "check", {
        **shared, "commit": entry["commit"], "exempt": exempt, "review": place(run / f"logs/{tid}-review.json"),
        **{key: place(path) if has_text(path) and not (exempt and key != "log") else "" for key, path in logs.items()}}


def review(run, state, task, shared):
    """The whole branch, or the correction alone while nothing was committed after it."""
    titles, history = {FIX: TITLE, **{t["id"]: t["title"] for t in state["tasks"]}}, ledger(run)
    proof = proofs(run, state, task_groups(run, state)["done"])
    shared = {**shared, "package": command(state, run, "package")}
    left = {tid: ", ".join(few(names)) for tid, names in left_behind(history).items()}
    fix, made = history.get(FIX, [{}])[-1], correction(state, history)
    corrected = made["commit"] if made else fix.get("head") if fix.get("status") == "rejected" else None
    if corrected == git(state["repo"], "rev-parse", "HEAD"):
        return "recheck", {**shared, "commit": made["commit"] if made else "", "items": bullets(fix.get("points", [])),
                           "notes": place(notes(run)) if has_text(notes(run)) else "",
                           "left": left.get(FIX, ""),
                           "weak": proof["weak"].get(FIX) or proof["exempt"].get(FIX, "")}
    return "review", {**shared, **{key: bullets(f"{tid} {titles[tid]}: {reason}" for tid, reason in values.items())
                                   for key, values in (("weak", proof["weak"]), ("exempt", proof["exempt"]), ("left", left))}}


def fix(run, state, task, shared):
    points = to_solve(run, state)
    edited(state)
    prepare_output(run, tasks=state["tasks"])  # a run started by an older version does not ignore the notes yet
    first = failed_once(ledger(run))
    return "fix", {**shared, "items": bullets(points), "files": ", ".join(declared(state)), "notes": place(notes(run)),
                   "retry": second(run, FIX, first) if first else "", "gate": command(state, run, "gate", "--fix"),
                   "blocked": command(state, run, "gate", '--fix --blocked --reason "<sentence>"')}


ROLES = {"implement": implement, "check": check, "review": review, "fix": fix}


def cmd_brief(run: Path, role: str, task=None) -> str:
    """The brief for a role. The project stays as it is: an interrupted gate is left to the commands that repair it."""
    if role not in ROLES:
        raise Refuse(f"unknown role {role}: use {', '.join(ROLES)}")
    state = load(run, reporting=True)
    if trouble := at_work(state["repo"], run)[2]:
        raise Refuse(trouble)
    if not current_inputs(state):
        raise Refuse("plan or spec changed or unverified, start a new run")
    found = None
    if role in ("implement", "check"):
        found = next((t for t in state["tasks"] if t["id"] == task), None)
        if not found:
            raise Refuse(f"unknown task id: {task}" if task else f"name the task for {role} with --task")
    run = output_dir(state["repo"], run)
    texts = criterion_texts(read_text(state["spec"])) if state.get("spec") else {}
    ids = found.get("covers", []) if found else state.get("criteria", [])
    shared = {"repo": place(state["repo"]), "run": place(run), "plan": place(state["plan"]), "spec": place(state.get("spec")),
              "criteria": bullets(f"{ac}: {texts.get(ac, '')}" for ac in ids), "status": command(state, run, "status")}
    if found:
        shared.update(id=found["id"], title=found["title"], files=", ".join(found["files"]), do=found["do"])
    text = render(*ROLES[role](run, state, found, shared))
    record(run, state, "brief", "ready", found and found["id"], reason=f"printed the {role} brief")
    return text
