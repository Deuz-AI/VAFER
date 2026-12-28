#!/usr/bin/env python
"""vafer_build: lint a build plan, gate each task on its own test command, and report from the ledger and git.

start, gate and package hold the checkout alone. Another one waits for its end, at most as long as its own --timeout and in
start ten minutes, then it refuses. The other commands take no lock, and say so when they find it held.
Every command but brief prints one JSON object on stdout. Exit 0 ok, 1 a check failed, 2 refused or bad input
(then the object is {"ok": false, "error": "..."}).
  lint <plan.md>  -> {ok, goal, suite, spec, tasks, flags, mode, est_agents, est_minutes}; exit 1 on flags.
      tasks: [{id, title, files, needs, consumes, produces, covers, run, proof, risk, effort, do}] in plan order, which
      is build order; flags: [{kind, task, detail}]; mode: session for up to three tasks, workflow for more.
      est_agents: the review and one per high-risk task; in a workflow also the start and one per task.
  start <run> <plan.md> <repo> [--python python] [--trailer "Token: value"]  -> the lint fields plus {run, repo, branch, created_branch, base, done,
      verified, parked, held, retrying, unfinished, pending_reviews, waiting, rejected}. tasks and the estimates cover
      only what is still to build, as {id, title, files, needs, risk, effort}; mode belongs to the whole plan. held: the
      files of parked tasks, which no other task may touch. waiting: the tasks of pending_reviews with the same fields.
      rejected: the tasks that a review has sent back, which it can do once. One that has no new version yet is the
      first of tasks.
      Refuses a git without a known author and a dirty tree, creates vafer-build/<run name> when on main or master,
      records the base and, as from, the branch it left (null when the run stays on an existing branch), and resumes from
      <run>/ledger.jsonl. A resume accepts changed files when all of them belong to
      the next task to build, and names them in unfinished. For the edits of a correction that was cut off it refuses
      and names the brief command that goes on with it. --python is the launcher in the commands that a brief
      prints; a resume keeps it. --trailer is a line for the end of every commit that the gate makes, such as
      Co-Authored-By: Name <mail>. Give it once for each line. A resume keeps the lines, or replaces all of them when it
      has the option. A line holds no double quote, backtick, dollar sign or backslash.
  brief <run> implement|check|review|fix [--task T1]  -> the instructions for that role as Markdown, from ../briefs.
      It changes no project file and refuses when the role has nothing to do now. After a correction, review prints
      the shorter brief that judges it. When logs/<id>-review.json says met false for the first commit of a high-risk
      task, the task is open again with two attempts: implement gives the reviewer's evidence, and no other task can be
      built before. check then shows both commits. met true for the same commit, written later, closes the task.
  gate <run> --tasks T1 [--message "..."] [--timeout 600]  or  gate <run> --blocked T1 [--reason "..."]
      -> {ok, results, passed, failed, stray, left, kept}. --blocked records a failed attempt without a test.
      A gate that had to wait for another one and finds a new entry for its task prints that entry and runs nothing.
      While another git process holds the index, it waits five seconds and refuses then, without an attempt.
      Runs one task in a clean checkout with only its own edits, logging into <run>/logs/<id>.log; on exit 0 commits only the task's declared
      files as "<id>: <title>", or with the one line after --message, and ends the message with the trailers given to
      start. A declared file that git ignores is a fail.
      Before the commit it runs the test again with the work files put back to HEAD
      (logs/<id>-removed.log): a pass there is a fail here. If that run breaks before an assertion, one more keeps the
      Python files but empties the functions the task added or changed (logs/<id>-emptied.log).
      proof: {result: proven|weak|exempt|vacuous, reason, exit, seconds}.
      results: [{task, status, commit, cmd, exit, seconds, proof?, log, reason?, tail?, patch?, final?, rejected?}],
      rejected being the {commit, evidence} of the review that sent the task back, tail
      being the last 30 log lines of a fail, and final true when no attempt can follow; exit 0 with no declared file
      changed is a fail. stray: undeclared changes, and after a final fail all that are left.
      left: new files that no task declares and that the test or a commit hook left behind, five of them and how many
      more there are. They were moved to logs/<id>-left/, and the gate went on. A copy with other content that is there
      already stays, the new one gets a number: notes.md.2. Such a file that was there before the gate is a refusal. So is
      a tracked file outside the task that the test changed, or a .gitignore: then nothing is moved. A refusal after a
      move names the files and the folder.
      kept: edits that somebody made to files of the task while the test ran without the change or git committed, as
      "<file> as git blob <id>". The gate put the tested version back; git cat-file blob <id> prints the edit.
      When a commit hook rewrites the task's files, as a formatter does, the test runs once more on them before the commit
      counts, whether the hook stages them or not. When git refuses the commit, the index is again what it was. The second failed attempt parks the task: its edits
      move to logs/<id>-parked.patch, which git apply restores, and its files go back to HEAD.
  gate <run> --fix [--exempt "<reason>"] [--message "..."] [--timeout 1800]  or  gate <run> --fix --blocked [--reason "..."]
      -> the same object for the one correction after a current branch review with open points, recorded as task R1.
      It has two attempts, may change every file the plan declares and runs the Run lines of the tasks that declare a
      changed file one after the other, or the Suite line when that had failed at this HEAD, which then counts as the run without the
      change. A pass is committed as "R1: Fix review findings", or with the one line after --message, and with the
      trailers given to start.
      After a first failure the edits stay in the tree and brief fix gives its reason. A second one is final: the edits move to logs/R1-parked.patch and the tree returns to HEAD.
      --blocked ends the correction at any point. After a failed attempt the entry repeats its reason and log, with the
      new reason as closed. When the correction has ended already, it prints the recorded result.
      With --exempt the proof is weak and the next review has to judge the reason. Nothing changed but
      logs/R1-notes.md written: status rejected, exit 0.
  package <run> [--timeout 1800]  -> {ok, diff, stat, commits, files, suite: {cmd, exit, seconds, last_line, log,
      uncommitted, left}, proof}. left: as in gate, moved to logs/suite-left/. proof: {proven: [ids], weak: {id: reason},
      exempt: {id: reason}, unrecorded: [ids]}.
      Writes diff.patch and stat.txt for base..HEAD and runs the Suite line; exit 2 on an empty
      range or a HEAD that does not descend from base. A failed suite still exits 0; status reports it.
  doctor <run> / finish <run>  -> read-only inventory of files, worktrees and events. branch is the one checked
      out now, run_branch that of the run and from the one start left, null when unknown. Like status they report as
      running that a gate, package or start is at work, and as interrupted what a killed one left behind: {marker, task,
      files, next}. start, gate and package put its files back and give a commit it made its ledger entry.
      For a folder without run.json they and status say, with exit 2, that no build was started there.
  status <run>  -> {ok, line, done, failed, parked, skipped, suite, branch, base, head, commits, findings, dropped,
      declined, result, reasons, to_fix, criteria, proof, patches, unrecorded, left, kept, rejected, card}; rejected:
      {id: [{commit, evidence}]} of each high-risk task whose last version its review rejects; to_fix: findings of severity high or
      medium, criteria and tests judged met false and a failed suite, 0 once the correction was used or while a task
      is open; patches: {id: file} of the parked tasks and a failed correction;
      left: {id or suite: files that its commands left behind}; kept: as in gate, per id; unrecorded: commits since base that the gate did not
      make. A weak task needs an entry under proof in review.json.
      Exit 1 on FAIL or INCOMPLETE. Writes verify.json and card.md, the evidence for each requirement. The card is
      for everybody: of a weak reason it has the name of the error alone, and paths are relative or start with ~. A task is done
      when its test passed and its commit is in HEAD's history. Two failed attempts park the task.

Stdlib only. It never pushes, never skips commit hooks, never commits an undeclared file and works only on
the branch start was on or created.
"""
from __future__ import annotations

import argparse, json, os, re, sys, unicodedata
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS.parents[1] / "verify" / "scripts")]
from vafer_brief import cmd_brief
from vafer_card import render
from vafer_delivery import DIFF, at_work, changed, check_started, few, git, git_run, inspect_run, owning_up, pending_reviews, record, survey, tidy
from vafer_fix import cmd_fix, cut_off, hunks, open_points, review_findings
from vafer_gate import cmd_gate
from vafer_lock import Refuse, alone
from vafer_plan import criterion_texts, estimate, exempt_reason, items, lint_file, lint_text, read_text
from vafer_proof import restore
from vafer_run import (branch_of, build_order, checkout, command, current_inputs, is_ancestor, ledger, left_behind, load,
                       next_task, patches, proofs, rejections, standing, task_groups, unrecorded)
from vafer_verify import assess_build, read_record, run_cmd, save_report, test_result
from vafer_workspace import FIX, check_fresh_build, output_dir, prepare_output

START_WAIT = 600  # seconds for another command to end; gate and package have --timeout

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refuse(f"{self.prog}: {message}")

def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name.replace("ı", "i")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "run"

def cmd_lint(plan: Path, repo=None):
    if not plan.is_file():
        raise Refuse(f"plan not found: {plan}")
    result = lint_file(plan, repo)
    return (0 if result["ok"] else 1), result

def launcher(text) -> str:
    """How the briefs print the launcher of Python. Its path, the most words that name a file, gets forward
    slashes and only for a space quotes: PowerShell does not run a quoted path. A name such as py -3 stays as it is."""
    words = (text or "").split()
    for count in range(len(words), 0, -1):
        path = " ".join(words[:count])
        if re.search(r"[\\/]", path) and Path(path).is_file():
            path = Path(path).absolute().as_posix()
            return " ".join([f'"{path}"' if " " in path else path, *words[count:]])
    return " ".join(words)

def trailer_lines(values) -> list:
    """The lines for the end of every commit. They are typed in shell commands, so four characters stay out."""
    for value in values:
        if value.splitlines() != [value] or not re.fullmatch(r"""[A-Za-z0-9-]+: (?=.*\S)[^"`$\\]+""", value):
            raise Refuse('--trailer needs one line such as "Co-Authored-By: Name <mail>", without double quotes, backticks, '
                         f"dollar signs and backslashes, not {value!r}")
    return [value.rstrip() for value in values]

def cmd_start(run: Path, plan: Path, repo: Path, python=None, trailers=None):
    trailers = trailer_lines(trailers) if trailers else None
    repo = repo.resolve()
    run = output_dir(repo, run)
    with alone(repo, START_WAIT):
        return start(run, plan, repo, python, trailers)

def start(run, plan, repo, python, trailers):
    restore(repo, run)
    code, result = cmd_lint(plan, repo)
    if code:
        return code, result
    top = git(repo, "rev-parse", "--show-toplevel")
    if not os.path.samefile(top, repo):
        raise Refuse(f"repo must be the top of a git working tree: {top}")
    if any(git_run(repo, "var", who).returncode for who in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT")):
        raise Refuse("git does not know who commits; set user.name and user.email with git config first")
    old = load(run) if (run / "run.json").is_file() else None
    unfinished = changed(repo)
    if unfinished and not (old and (task := next_task(old, task_groups(run, old))) and set(unfinished) <= set(task["files"])):
        if old and cut_off(run, old, unfinished):
            again = command({**old, "python": launcher(python or old.get("python"))}, run, "brief", "fix")
            raise Refuse(f"the correction of this run has unfinished edits in {', '.join(unfinished[:10])}. To go on with it, run {again}")
        raise Refuse("working tree has uncommitted changes; commit or stash them first: " + ", ".join(unfinished[:10]))
    branch, created = branch_of(repo), False
    left_branch = (old or {}).get("from")
    if old:
        if Path(old["repo"]).resolve() != repo or old.get("fingerprint") != result["fingerprint"]:
            raise Refuse("repository, plan or spec changed or unverified, start a new run")
        base = old["base"]
        if not is_ancestor(repo, base):
            raise Refuse("branch no longer descends from the recorded base")
    elif (run / "ledger.jsonl").exists():
        raise Refuse("ledger without run.json, start a new run")
    else:
        check_fresh_build(run, result["tasks"])
        base = git(repo, "rev-parse", "HEAD")
        if branch in ("main", "master"):
            new = f"vafer-build/{slug(run.name)}"
            if git_run(repo, "rev-parse", "--verify", "-q", f"refs/heads/{new}").returncode == 0:
                raise Refuse(f"branch {new} already exists; pick another run folder name")
            git(repo, "switch", "-q", "-c", new)
            left_branch, branch, created = branch, new, True
    created_run = not run.exists()
    prepare_output(run, tasks=result["tasks"])
    manifest = read_record(SCRIPTS.parents[2] / ".claude-plugin/plugin.json")
    state = {"version": manifest.get("version", "unknown"),
             "repo": str(repo), "plan": str(plan.resolve()), "branch": branch, "from": left_branch, "base": base, "goal": result["goal"],
             "python": launcher(python or (old or {}).get("python")) or "python",
             "trailers": trailers or (old or {}).get("trailers", []),
             **{k: result[k] for k in ("spec", "criteria", "fingerprint", "suite", "tasks")}}
    groups = task_groups(run, state)
    done, parked = groups["done"], groups["parked"]
    (run / "run.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    record(run, state, "resume" if old else "start", "ready", created=created_run)
    history = ledger(run)
    pending = pending_reviews(run, state, standing(state, history, done), done)
    order = [{key: t[key] for key in ("id", "title", "files", "needs", "risk", "effort")} for t in build_order(state, groups)]
    left = [t for t in order if t["id"] not in done + parked]
    verified = not left and not parked and cmd_status(run)[1]["ok"]
    return 0, {**result, "run": str(run), "repo": str(repo), "branch": branch, "created_branch": created,
               "base": base, "done": done, "verified": verified, "tasks": left, "pending_reviews": pending,
               "waiting": [t for t in order if t["id"] in pending], "rejected": list(rejections(run, state, history)),
               "parked": parked, "held": [f for t in result["tasks"] if t["id"] in parked for f in t["files"]],
               "retrying": groups["failed"], "unfinished": unfinished,
               **estimate(left, result["mode"], len(pending), final=(left or done) and not verified)}

def cmd_package(run: Path, timeout: int):
    trace = {"left": [], "kept": []}
    with checkout(run, timeout), owning_up(run, "suite", trace):
        return package(run, timeout, trace["left"])

def package(run, timeout, left):
    state = load(run)
    repo, base = state["repo"], state["base"]
    head = git(repo, "rev-parse", "HEAD")
    if head == base:
        raise Refuse("nothing to package: HEAD is still at base")
    if not is_ancestor(repo, base, head):
        raise Refuse(f"HEAD {head[:10]} does not descend from base {base[:10]}")
    rng = f"{base}..{head}"
    diff = git_run(repo, *DIFF, rng)
    if diff.returncode:
        raise Refuse("cannot generate review diff")
    (run / "diff.patch").write_bytes(diff.stdout)
    (run / "stat.txt").write_text(git(repo, *DIFF, "--stat", rng) + "\n", encoding="utf-8")
    log = run / "logs" / "suite.log"
    # Invalidate old evidence before a rerun, including a rerun interrupted at the same HEAD.
    (run / "suite.json").write_text("{}", encoding="utf-8")
    review = run / "review.json"
    if review.is_file():
        review.replace(run / "review.previous.json")
    before, seen = changed(repo), survey(repo)
    code, seconds = run_cmd(state["suite"], repo, log, timeout)
    tidy(repo, run, "suite", seen, left, before)
    lines = [x for x in read_text(log).splitlines() if x.strip()]
    suite = {"head": head, "after_head": git(repo, "rev-parse", "HEAD"), "fingerprint": state["fingerprint"],
             "before": before, "result": test_result(log, code), "cmd": state["suite"], "exit": code,
             "seconds": seconds, "last_line": lines[-1] if lines else "",
             "log": str(log), "uncommitted": changed(repo), "left": left}  # the suite ran on these too, not only on HEAD
    (run / "suite.json").write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
    return 0, {"ok": True, "head": head, "diff": str(run / "diff.patch"), "stat": str(run / "stat.txt"),
               "commits": int(git(repo, "rev-list", "--count", rng)),
               "files": len(git(repo, "diff", "--name-only", rng).splitlines()), "suite": {**suite, "left": few(left)},
               "proof": proofs(run, state, task_groups(run, state)["done"])}

def cmd_status(run: Path):
    check_started(run)
    state = load(run, reporting=True)
    repo = state["repo"]
    notes = [f"## {t['id']}\n\n{read_text(log)}" for t in state["tasks"]
             if (log := run / "logs" / f"{t['id']}-debug.md").is_file()]
    if notes:
        (run / "debug.md").write_text("\n\n".join(notes), encoding="utf-8")
    groups = task_groups(run, state)
    head = git(repo, "rev-parse", "HEAD")
    suite = read_record(run / "suite.json")
    review = read_record(run / "review.json")
    findings, dropped, declined = review_findings(review, repo, hunks(repo, state["base"]))
    proof = proofs(run, state, groups["done"], review if review.get("head") == head else None)
    verdict = assess_build(state, head, groups, current_inputs(state), suite, review, dropped, changed(repo), proof)
    history = ledger(run)
    valid = standing(state, history, groups["done"])
    pending = pending_reviews(run, state, valid, groups["done"])
    rejected = {tid: said for tid, said in rejections(run, state, history).items()  # those that the present version answers are past
                if tid not in groups["done"] or said[-1]["commit"] == valid[tid][-1]["commit"]}
    if unread := [tid for tid in pending if tid not in rejected]:
        verdict["reasons"].append("independent task review required: " + ", ".join(unread))
    for tid, said in rejected.items():
        verdict["reasons"].append((f"independent reviews reject both versions of {tid}, see logs/{tid}-review.json: " if len(said) > 1 else
                                   f"the independent review rejects {tid}: ") + "; ".join(f"{x['commit'][:7]} {x['evidence']}" for x in said))
    if pending or rejected:
        if verdict["result"] == "PASS":
            verdict["result"] = "INCOMPLETE"
    verdict["pending_reviews"] = pending
    busy, cut, trouble = at_work(repo, run)
    if trouble:
        verdict["reasons"].append(trouble)
        if verdict["result"] == "PASS":
            verdict["result"] = "INCOMPLETE"
    points = open_points(state, head, groups, history, suite, review, dropped)[0]
    fix, saved = history.get(FIX, [{}])[-1], list(groups["parked"])
    if fix.get("final") and fix.get("head") == head:  # the verdict stays, for the commit is the same
        verdict["reasons"].append(f"the correction failed: {fix.get('reason')}")
        saved.append(FIX)
    k = len(suite["uncommitted"]) if isinstance(suite.get("uncommitted"), list) else 0
    rest = ", ".join(f"{len(v)} {k}" for k, v in groups.items() if k != "done" and v)
    line = (f"vafer:build {len(groups['done'])}/{len(state['tasks'])} tasks done" + (f" ({rest})" if rest else "")
            + f", suite {verdict['suite']}" + (f" ({k} uncommitted file{'s' if k > 1 else ''} in the tree)" if k else "")
            + f", {len(findings)} finding{'s' if len(findings) != 1 else ''}"
            + (f" ({dropped} outside the diff dropped)" if dropped else ""))
    commits = int(git(repo, "rev-list", "--count", f"{state['base']}..HEAD")) if is_ancestor(repo, state["base"]) else 0
    ac = verdict["criteria"]
    testable = [t for t in state["tasks"] if t["id"] not in proof["exempt"]
                and (t["id"] in groups["done"] or not exempt_reason(t.get("proof")))]
    line += (f", {len(ac['met'])}/{ac['total']} criteria, {sum(tid != FIX for tid in proof['proven'])}/{len(testable)} tests proven"
             f", {verdict['result']}")
    left = left_behind({**history, "suite": [suite]})
    report = {**verdict, "line": line, "to_fix": len(points), "proof": proof, **groups, "rejected": rejected, "patches": patches(run, state, saved),
        "unrecorded": unrecorded(state, history), "branch": state["branch"],
        "base": state["base"], "head": head, "commits": commits, "findings": findings, "dropped": dropped,
        "declined": declined, "running": busy, "interrupted": cut, "left": {tid: few(names) for tid, names in left.items()},
        "kept": left_behind(history, "kept"), "card": str(run / "card.md")}
    prepare_output(run, tasks=state["tasks"])  # a run started by an older version does not ignore the card yet
    texts = criterion_texts(read_text(state["spec"]) if Path(state.get("spec") or "").is_file() else "")
    card = render(state, report, texts, review, valid, len(testable))
    (run / "card.md").write_text(card, encoding="utf-8", newline="\n")
    return save_report(run, report)

def gate(a):
    """One task, or with --fix the correction after the branch review."""
    if a.fix:
        if a.tasks or a.blocked:
            raise Refuse("--fix takes no task")
        return cmd_fix(a.run, a.timeout or 1800, a.exempt, a.blocked is not None, a.reason, a.message)
    if a.exempt is not None:
        raise Refuse("--exempt belongs to --fix; a task has its Proof line in the plan")
    if a.blocked == "":
        raise Refuse("name the task after --blocked")
    return cmd_gate(a.run, items(a.tasks, r"[,;\s]+"), a.timeout or 600, items(a.blocked), a.reason, a.message)

def run_folder(run: Path) -> Path:
    """The absolute path of an existing run, however it was typed. Git runs in the project, not where the command was typed."""
    repo = read_record(run / "run.json").get("repo")
    return output_dir(repo, run) if isinstance(repo, str) else run

def arguments() -> Parser:
    """The parser of the command line. The tests hold every command that a text shows against it."""
    parser = Parser(prog="vafer_build.py", description="Gate a vafer:build plan task by task.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, places in (("lint", ("plan",)), ("start", ("run", "plan", "repo")), ("gate", ("run",)),
                         ("package", ("run",)), ("status", ("run",)), ("brief", ("run",)), ("doctor", ("run",)), ("finish", ("run",))):
        p = sub.add_parser(name)
        for place in places:
            p.add_argument(place, type=Path)
        if name in ("gate", "package"):
            p.add_argument("--timeout", type=int, default=None if name == "gate" else 1800)
    sub.choices["start"].add_argument("--python")
    sub.choices["start"].add_argument("--trailer", action="append")
    for option in ("--tasks", "--reason"):
        sub.choices["gate"].add_argument(option, default="")
    sub.choices["gate"].add_argument("--blocked", nargs="?", const="")
    sub.choices["gate"].add_argument("--fix", action="store_true")
    for option in ("--exempt", "--message"):
        sub.choices["gate"].add_argument(option)
    sub.choices["brief"].add_argument("role")
    sub.choices["brief"].add_argument("--task")
    return parser

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to a legacy code page
    try:
        a = arguments().parse_args(argv)
        if a.cmd in ("gate", "package", "status"):
            a.run = run_folder(a.run)
        code, out = {"doctor": lambda: inspect_run(a.run), "finish": lambda: inspect_run(a.run),
                     "lint": lambda: cmd_lint(a.plan),
                     "start": lambda: cmd_start(a.run, a.plan, a.repo, a.python, a.trailer),
                     "gate": lambda: gate(a),
                     "brief": lambda: (0, cmd_brief(a.run, a.role, a.task)),
                     "package": lambda: cmd_package(a.run, a.timeout), "status": lambda: cmd_status(a.run)}[a.cmd]()
    except (Refuse, OSError, ValueError) as exc:
        code, out = 2, {"ok": False, "error": str(exc)}
    print(out if isinstance(out, str) else json.dumps(out, ensure_ascii=False))
    return code

if __name__ == "__main__":
    sys.exit(main())
