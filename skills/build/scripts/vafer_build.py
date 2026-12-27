#!/usr/bin/env python
"""vafer_build: lint a build plan, gate each task on its own test command, and report from the ledger and git.

Every command prints one JSON object on stdout. Exit 0 ok, 1 a check failed, 2 refused or bad input
(then the object is {"ok": false, "error": "..."}).
  lint <plan.md> [--width 6]  -> {ok, goal, suite, spec, tasks, waves, flags, est_agents, est_minutes}; exit 1 on
      flags. tasks: [{id, title, files, needs, consumes, produces, covers, run, effort, do}]; waves: [["T1", "T2"], ["T3"]];
      flags: [{kind, task, detail}]; est_agents = tasks + waves + 2 (implementers, gates, start, review), or 1.
  start <run> <plan.md> <repo> [--width 6]  -> the lint fields plus {run, repo, branch, created_branch, base, done}.
      Refuses a dirty tree, creates vafer-build/<run name> when on main or master, records the base and resumes
      from <run>/ledger.jsonl: tasks, waves and the estimates cover only the tasks still to build.
  gate <run> --tasks T1 [--blocked T1] [--timeout 600] -> {ok, results, passed, failed, stray}.
      Runs one task in a clean checkout with only its own edits, logging into <run>/logs/<id>.log; on exit 0 commits only the task's declared
      files as "<id>: <title>". Before the commit it runs the test again with the work files put back to HEAD
      (logs/<id>-removed.log): a pass there is a fail here. If that run breaks before an assertion, one more keeps the
      Python files but empties the functions the task added or changed (logs/<id>-emptied.log).
      proof: {result: proven|weak|exempt|vacuous, reason, exit, seconds}.
      results: [{task, status, commit, cmd, exit, seconds, proof?, log, reason?, tail?}], tail
      being the last 30 log lines of a fail; exit 0 with no declared file changed is a fail. stray: undeclared changes.
  package <run> [--timeout 1800]  -> {ok, diff, stat, commits, files, suite: {cmd, exit, seconds, last_line, log,
      uncommitted}, proof}. proof: {proven: [ids], weak: {id: reason}, exempt: {id: reason}, unrecorded: [ids]}.
      Writes diff.patch and stat.txt for base..HEAD and runs the Suite line; exit 2 on an empty
      range or a HEAD that does not descend from base. A failed suite still exits 0; status reports it.
  doctor <run> / finish <run>  -> read-only workspace, worktree and event inventory. Like status they report files an
      interrupted gate left swapped as interrupted: {marker, task, files, next}; start, gate and package restore them.
  status <run>  -> {ok, line, done, failed, parked, skipped, suite, branch, base, head, commits, findings, dropped,
      declined, result, reasons, criteria, proof, card}; a weak task needs an entry under proof in review.json.
      Exit 1 on FAIL or INCOMPLETE. Writes verify.json and card.md, the evidence for each requirement. A task is done
      when its test passed and its commit is in HEAD's history. Two failed attempts park the task.

Stdlib only. It never pushes, never skips commit hooks, never commits an undeclared file and works only on
the branch start was on or created.
"""
from __future__ import annotations

import argparse, json, os, re, subprocess, sys, unicodedata
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path[:0] = [str(SCRIPTS), str(SCRIPTS.parents[1] / "verify" / "scripts")]
from vafer_card import render
from vafer_delivery import changed, git_run, inspect_run, interrupted, payload, pending_reviews, record
from vafer_plan import WIDTH, criterion_texts, estimate, exempt_reason, fingerprint, items, lint_file, lint_text, make_waves, norm_path, read_text
from vafer_proof import check, proof_report, restore
from vafer_workspace import check_fresh_build, output_dir, pending_inputs, prepare_output
from vafer_verify import assess_build, read_record, run_cmd, save_report, test_result

TAIL = 30
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
RANK = {"low": 1, "medium": 2, "high": 3}
DIFF = ("diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")  # whatever the repo config

class Refuse(Exception):
    """A refusal or bad input: exit 2 with {"ok": false, "error": ...}."""

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refuse(f"{self.prog}: {message}")

def git(repo, *args) -> str:
    p = git_run(repo, *args)
    if p.returncode:
        raise Refuse(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
    return p.stdout.decode("utf-8", "replace").strip()

def is_ancestor(repo, commit, head="HEAD") -> bool:
    return bool(commit) and git_run(repo, "merge-base", "--is-ancestor", commit, head).returncode == 0

def branch_of(repo) -> str:
    p = git_run(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if p.returncode:
        raise Refuse("HEAD is detached; check out a branch first")
    return p.stdout.decode("utf-8").strip()

def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name.replace("ı", "i")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "run"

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

def cmd_lint(plan: Path, width: int, repo=None):
    if not plan.is_file():
        raise Refuse(f"plan not found: {plan}")
    result = lint_file(plan, width, repo)
    return (0 if result["ok"] else 1), result

def cmd_start(run: Path, plan: Path, repo: Path, width: int):
    repo = repo.resolve()
    run = output_dir(repo, run)
    restore(repo, run)
    code, result = cmd_lint(plan, width, repo)
    if code:
        return code, result
    top = git(repo, "rev-parse", "--show-toplevel")
    if not os.path.samefile(top, repo):
        raise Refuse(f"repo must be the top of a git working tree: {top}")
    if dirty := changed(repo, pending_inputs(repo, run, plan, result["spec"])):
        raise Refuse("working tree has uncommitted changes; commit or stash them first: " + ", ".join(dirty[:10]))
    old = load(run) if (run / "run.json").is_file() else None
    branch, created = branch_of(repo), False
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
            branch, created = new, True
    created_run = not run.exists()
    prepare_output(run, tasks=result["tasks"])
    manifest = read_record(SCRIPTS.parents[2] / ".claude-plugin/plugin.json")
    state = {"version": manifest.get("version", "unknown"),
             "repo": str(repo), "plan": str(plan.resolve()), "branch": branch, "base": base, "goal": result["goal"],
             **{k: result[k] for k in ("spec", "criteria", "fingerprint", "suite", "tasks")}}
    groups = task_groups(run, state)
    done, parked = groups["done"], groups["parked"]
    (run / "run.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    record(run, state, "resume" if old else "start", "ready", created=created_run)
    pending = pending_reviews(run, state, ledger(run), done)
    waves = make_waves(result["tasks"], set(done + parked), width)
    remaining = [t for t in result["tasks"] if t["id"] not in done]
    verified = not remaining and cmd_status(run)[1]["ok"]
    count = len(remaining) - len(parked)
    costs = estimate(count, count)
    costs["est_agents"] += len(pending) + sum(t.get("risk") == "high" and t["id"] not in parked for t in remaining)
    if done and not waves and not verified:
        costs["est_agents"] += 1  # interrupted after the last gate, before a valid review
    return 0, {**result, "run": str(run), "repo": str(repo), "branch": branch, "created_branch": created,
               "base": base, "done": done, "verified": verified, "tasks": remaining, "waves": waves,
               "pending_reviews": pending, "parked": parked, "retrying": groups["failed"], **costs}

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

def proofs(run, state, done, review=None):
    history = ledger(run)
    return proof_report(state, {tid: history[tid] for tid in done}, review or {})

def cmd_gate(run: Path, ids: list, timeout: int, blocked=()):
    state = load(run)
    repo, tasks = state["repo"], {t["id"]: t for t in state["tasks"]}
    unknown = [i for i in ids if i not in tasks]
    if unknown or not ids:
        raise Refuse(f"unknown task ids: {', '.join(unknown) or '(none given)'}")
    if len(ids) != 1:
        raise Refuse("gate one task at a time in this checkout")
    if set(blocked) - set(ids):
        raise Refuse("blocked tasks must be in --tasks")
    history = ledger(run)
    groups = task_groups(run, state)
    tid = ids[0]
    if tid in groups["parked"]:
        raise Refuse("retry limit reached for " + tid)
    held = {p.casefold() for other in groups["failed"] + groups["parked"] if other != tid
            for p in tasks[other]["files"]}
    if held.intersection(p.casefold() for p in tasks[tid]["files"]):
        raise Refuse("task overlaps an unfinished attempt")
    if tid in groups["done"]:
        if changed(repo):
            raise Refuse("completed task has new edits")
        return 0, {"ok": True, "results": [history[tid][-1]], "passed": ids, "failed": [], "stray": []}
    if pending := pending_reviews(run, state, history, groups["done"]):
        raise Refuse("independent task review required: " + ", ".join(pending))
    for tid in ids:
        for dep in tasks[tid]["needs"]:
            if not history.get(dep) or not passed(state, tasks[dep], history[dep][-1]):
                raise Refuse(f"{tid} needs a passing commit for {dep}")
    results = []

    def snapshot():
        if not current_inputs(state) or branch_of(repo) != state["branch"]:
            raise Refuse("inputs or branch changed during gate")
        return payload(repo, tasks[tid]["files"], changed(repo), git(repo, "rev-parse", "HEAD"))
    for tid in ids:
        t, log = tasks[tid], run / "logs" / f"{tid}.log"
        if tid in blocked:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text("Implementer blocked. No test or commit attempted.\n", encoding="utf-8")
            code, seconds = None, 0
        else:
            before = snapshot()
            code, seconds = run_cmd(t["run"], repo, log, timeout)
        status, commit, reason = "fail", None, ("timeout" if code is None else f"exit {code}")
        outcome, proof = test_result(log, code), None
        if tid in blocked:
            reason = "implementer blocked"
        elif outcome == "INCOMPLETE":
            reason = "no tests discovered"
        elif outcome == "PASS":
            if before != snapshot():
                raise Refuse("task files or HEAD changed during test")
            now = set(changed(repo))
            mine = [f for f in t["files"] if f in now]
            proof = check(repo, run, t, seconds, timeout) if mine else None
            if before != snapshot():
                raise Refuse("task files or HEAD changed during the run without the change")
            vacuous = proof and proof["result"] == "vacuous"
            steps = [("add", "--", *mine), ("commit", "-q", "--only", "-m", f"{tid}: {t['title']}", "--", *mine)]
            outs = []
            for step in steps if mine and not vacuous else []:
                if step[0] == "commit":
                    tested_tree = git(repo, "write-tree")
                outs.append(git_run(repo, *step))
                if outs[-1].returncode:
                    break
            with open(log, "ab") as fh:
                fh.write(b"".join(p.stdout + p.stderr for p in outs))
            if not mine:
                reason = "the Run line passed but no declared file changed"
            elif vacuous:
                reason = proof["reason"]
            elif all(p.returncode == 0 for p in outs):
                if git(repo, "rev-parse", "HEAD^{tree}") != tested_tree:
                    reason = "commit hook changed tested files; inspect HEAD before retry"
                else:
                    status, commit, reason = "pass", git(repo, "rev-parse", "HEAD"), None
            else:
                reason = "git add or commit failed; see the log"
        entry = {"task": tid, "status": status, "result": outcome if status == "pass" or outcome == "INCOMPLETE" else "FAIL", "commit": commit, "cmd": t["run"], "exit": code, "seconds": seconds,
                 "fingerprint": state["fingerprint"],
                 **({"proof": proof} if proof else {}), **({"reason": reason} if reason else {})}
        with open(run / "ledger.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        record(run, state, "gate", entry["result"], tid)
        tail = "\n".join(read_text(log).splitlines()[-TAIL:])
        results.append({**entry, "log": str(log), **({"tail": tail} if status == "fail" else {})})
    declared = {f for tid in ids for f in tasks[tid]["files"]}
    failed = [r["task"] for r in results if r["status"] == "fail"]
    return (1 if failed else 0), {"ok": not failed, "results": results, "failed": failed,
                                  "passed": [r["task"] for r in results if r["status"] == "pass"],
                                  "stray": sorted(set(changed(repo)) - declared)}

def cmd_package(run: Path, timeout: int):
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
    before = changed(repo)
    code, seconds = run_cmd(state["suite"], repo, log, timeout)
    lines = [x for x in read_text(log).splitlines() if x.strip()]
    suite = {"head": head, "after_head": git(repo, "rev-parse", "HEAD"), "fingerprint": state["fingerprint"],
             "before": before, "result": test_result(log, code), "cmd": state["suite"], "exit": code,
             "seconds": seconds, "last_line": lines[-1] if lines else "",
             "log": str(log), "uncommitted": changed(repo)}  # the suite ran on these too, not only on HEAD
    (run / "suite.json").write_text(json.dumps(suite, ensure_ascii=False), encoding="utf-8")
    return 0, {"ok": True, "head": head, "diff": str(run / "diff.patch"), "stat": str(run / "stat.txt"),
               "commits": int(git(repo, "rev-list", "--count", rng)),
               "files": len(git(repo, "diff", "--name-only", rng).splitlines()), "suite": suite,
               "proof": proofs(run, state, task_groups(run, state)["done"])}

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

def cmd_status(run: Path):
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
    pending = pending_reviews(run, state, ledger(run), groups["done"])
    if pending:
        verdict["reasons"].append("independent task review required: " + ", ".join(pending))
        if verdict["result"] == "PASS":
            verdict["result"] = "INCOMPLETE"
    verdict["pending_reviews"] = pending
    if cut := interrupted(run):
        verdict["reasons"].append(f"a gate was interrupted, {cut['marker']} names files to put back: {cut['next']}")
        if verdict["result"] == "PASS":
            verdict["result"] = "INCOMPLETE"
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
    line += (f", {len(ac['met'])}/{ac['total']} criteria, {len(proof['proven'])}/{len(testable)} tests proven"
             f", {verdict['result']}")
    report = {**verdict, "line": line, "proof": proof, **groups, "branch": state["branch"],
        "base": state["base"], "head": head, "commits": commits, "findings": findings, "dropped": dropped,
        "declined": declined, "interrupted": cut, "card": str(run / "card.md")}
    prepare_output(run, tasks=state["tasks"])  # a run started by an older version does not ignore the card yet
    texts = criterion_texts(read_text(state["spec"]) if Path(state.get("spec") or "").is_file() else "")
    card = render(state, report, texts, review, ledger(run), len(testable))
    (run / "card.md").write_text(card, encoding="utf-8", newline="\n")
    return save_report(run, report)

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to a legacy code page
    parser = Parser(prog="vafer_build.py", description="Gate a vafer:build plan task by task.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, places in (("lint", ("plan",)), ("start", ("run", "plan", "repo")), ("gate", ("run",)),
                         ("package", ("run",)), ("status", ("run",)), ("doctor", ("run",)), ("finish", ("run",))):
        p = sub.add_parser(name)
        for place in places:
            p.add_argument(place, type=Path)
        if name in ("lint", "start"):
            p.add_argument("--width", type=int, default=WIDTH)
        if name in ("gate", "package"):
            p.add_argument("--timeout", type=int, default=600 if name == "gate" else 1800)
    sub.choices["gate"].add_argument("--tasks", required=True)
    sub.choices["gate"].add_argument("--blocked", default="")
    try:
        a = parser.parse_args(argv)
        code, out = {"doctor": lambda: inspect_run(a.run), "finish": lambda: inspect_run(a.run),
                     "lint": lambda: cmd_lint(a.plan, a.width),
                     "start": lambda: cmd_start(a.run, a.plan, a.repo, a.width),
                     "gate": lambda: cmd_gate(a.run, items(a.tasks, r"[,;\s]+"), a.timeout, items(a.blocked)),
                     "package": lambda: cmd_package(a.run, a.timeout), "status": lambda: cmd_status(a.run)}[a.cmd]()
    except (Refuse, OSError, ValueError) as exc:
        code, out = 2, {"ok": False, "error": str(exc)}
    print(json.dumps(out, ensure_ascii=False))
    return code

if __name__ == "__main__":
    sys.exit(main())
