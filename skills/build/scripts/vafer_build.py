#!/usr/bin/env python
"""vafer_build: lint a build plan, gate each task on its own test command, and report from the ledger and git.

Every command prints one JSON object on stdout. Exit 0 ok, 1 a check failed, 2 refused or bad input
(then the object is {"ok": false, "error": "..."}).
  lint <plan.md> [--width 6]  -> {ok, goal, suite, spec, tasks, waves, flags, est_agents, est_minutes}; exit 1 on
      flags. tasks: [{id, title, files, needs, consumes, produces, run, effort, do}]; waves: [["T1", "T2"], ["T3"]];
      flags: [{kind, task, detail}]; est_agents = tasks + waves + 2 (implementers, gates, start, review), or 1.
  start <run> <plan.md> <repo> [--width 6]  -> the lint fields plus {run, repo, branch, created_branch, base, done}.
      Refuses a dirty tree, creates vafer-build/<run name> when on main or master, records the base and resumes
      from <run>/ledger.jsonl: tasks, waves and the estimates cover only the tasks still to build.
  gate <run> --tasks T1,T2 [--timeout 600]  -> {ok, results, passed, failed, stray}; exit 1 when a task failed.
      Runs each Run line through the shell into <run>/logs/<id>.log; on exit 0 commits only the task's declared
      files as "<id>: <title>". results: [{task, status, commit, cmd, exit, seconds, log, reason?, tail?}], tail
      being the last 30 log lines of a fail; exit 0 with no declared file changed is a fail. stray: undeclared changes.
  package <run> [--timeout 1800]  -> {ok, diff, stat, commits, files, suite: {cmd, exit, seconds, last_line, log,
      uncommitted}}. Writes diff.patch and stat.txt for base..HEAD and runs the Suite line; exit 2 on an empty
      range or a HEAD that does not descend from base. A failed suite still exits 0; status reports it.
  status <run>  -> {ok, line, done, failed, parked, skipped, suite, branch, base, head, commits, findings, dropped,
      declined}; exit 1 when the suite failed. Done means the pass commit is in HEAD's history; parked means two
      fails. review.json findings outside the diff hunks are dropped; findings on one file:line are merged.

Stdlib only. It never pushes, never skips commit hooks, never commits an undeclared file and works only on
the branch start was on or created.
"""
from __future__ import annotations

import argparse, json, os, re, signal, subprocess, sys, time, unicodedata
from pathlib import Path

MAX_TASKS, WIDTH, TAIL = 12, 6, 30
EFFORTS = ("low", "medium", "high")
TASK_HEAD = re.compile(r"^##\s+(T\d+)\s*:\s*(.*?)\s*$")
HEAD_FIELD = re.compile(r"^\s*\**(Goal|Suite|Spec)\**\s*:\**\s*(.*?)\s*$", re.I)
TASK_FIELD = re.compile(r"^\s*(?:[-*]\s+)?\**(Files|Needs|Consumes|Produces|Run|Effort|Do)\**\s*:\**\s*(.*?)\s*$", re.I)
PLACEHOLDER = re.compile(r"\b(?:TBD|TODO)\b|(?i:as appropriate)")
BAD_PATH = re.compile(r"^(?:[A-Za-z]:|[/\\~])|[*?\[]|/$")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@")
RANK = {"low": 1, "medium": 2, "high": 3}
DIFF = ("diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/")  # whatever the repo config

class Refuse(Exception):
    """A refusal or bad input: exit 2 with {"ok": false, "error": ...}."""

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refuse(f"{self.prog}: {message}")

def read_text(path) -> str:
    return Path(path).read_bytes().decode("utf-8-sig", errors="replace")

def items(value: str, sep=r"[,;]") -> list:
    out = [x.strip().strip("`").strip() for x in re.split(sep, value or "")]
    return [x for x in out if x and x.lower() not in ("none", "-", "n/a")]

def norm_path(path: str) -> str:
    return re.sub(r"^\./", "", path.replace("\\", "/"))

def parse(text: str):
    """Header fields before the first task, then '## T<n>: <title>' blocks. Do runs to the end of its block."""
    head, raw, cur, fence = {}, [], None, None
    for line in text.splitlines():
        fm, fenced = FENCE.match(line), fence  # inside a ``` or ~~~ fence every line is plain Do text
        if fm and (not fence or fm[1][0] == fence[0] and len(fm[1]) >= len(fence) and not fm[2].strip()):
            fence = None if fence else fm[1]
        if fenced:
            cur is not None and cur["do"] is not None and cur["do"].append(line)
        elif m := TASK_HEAD.match(line):
            cur = {"id": m[1], "title": m[2], "fields": {}, "do": None}
            raw.append(cur)
        elif line.startswith("## "):
            cur = None
        elif cur is None:
            if not raw and (h := HEAD_FIELD.match(line)):
                head.setdefault(h[1].capitalize(), h[2].strip("`"))
        elif cur["do"] is not None:
            cur["do"].append(line)
        elif f := TASK_FIELD.match(line):
            key = f[1].capitalize()
            if key == "Do":
                cur["do"] = [f[2]]
            else:
                cur["fields"].setdefault(key, f[2])
    tasks = []
    for r in raw:
        f = r["fields"]
        tasks.append({"id": r["id"], "title": r["title"], "files": [norm_path(p) for p in items(f.get("Files"))],
                      "needs": items(f.get("Needs"), r"[,;\s]+"), "consumes": items(f.get("Consumes")),
                      "produces": items(f.get("Produces")), "run": (f.get("Run") or "").strip().strip("`").strip(),
                      "effort": (f.get("Effort") or "medium").strip().lower(),
                      "do": "\n".join(r["do"] or []).strip()})
    return head, tasks, ([cur and cur["id"]] if fence else [])  # the task holding a fence that never closed

def make_waves(tasks, done=(), width=WIDTH) -> list:
    """Dependency layers in plan order, each split so a wave shares no file and holds at most width tasks."""
    layer = {}
    for t in tasks:
        if t["id"] not in done:
            layer[t["id"]] = 1 + max([layer[n] for n in t["needs"] if n in layer] or [-1])
    waves = []
    for level in sorted(set(layer.values())):
        buckets = []
        for t in tasks:
            if layer.get(t["id"]) != level or t["id"] in done:
                continue
            files = set(t["files"])
            b = next((b for b in buckets if len(b[0]) < width and not b[1] & files), None)
            if b is None:
                buckets.append(b := ([], set()))
            b[0].append(t["id"])
            b[1].update(files)
        waves += [b[0] for b in buckets]
    return waves

def estimate(n_tasks: int, n_waves: int) -> dict:
    return {"est_agents": n_tasks + n_waves + (2 if n_tasks else 1), "est_minutes": 5 * n_waves + 5}

def lint_text(text: str, width: int = WIDTH) -> dict:
    head, tasks, unclosed = parse(text)
    flags = []
    flag = lambda kind, task, detail: flags.append({"kind": kind, "task": task, "detail": detail})  # noqa: E731
    for key in ("Goal", "Suite"):
        if not head.get(key):
            flag("missing-header", None, f"no '{key}:' line before the first task")
    if not tasks:
        flag("no-tasks", None, "no '## T<n>: <title>' blocks")
    if len(tasks) > MAX_TASKS:
        flag("too-many-tasks", None, f"{len(tasks)} tasks; split the plan into runs of at most {MAX_TASKS}")
    for tid in unclosed:
        flag("open-fence", tid, "a ``` or ~~~ fence is never closed, so every later line, task headings too, is Do text")
    index, ancestors = {}, {}
    for i, t in enumerate(tasks):
        tid = t["id"]
        if tid in index:
            flag("duplicate-id", tid, f"{tid} is used twice")
        index.setdefault(tid, i)
        for key in ("files", "run", "do"):
            if not t[key]:
                flag("missing-field", tid, f"no {key.capitalize()}: line")
        anc = set()
        for n in t["needs"]:
            if n not in {x["id"] for x in tasks}:
                flag("unknown-need", tid, f"Needs {n}, which is not in the plan")
            elif index.get(n, i) >= i:
                flag("later-need", tid, f"Needs {n}, which is not an earlier task")
            else:
                anc |= {n} | ancestors.get(n, set())
        ancestors.setdefault(tid, anc)
        produced = {p for a in anc for p in tasks[index[a]]["produces"]}
        for c in t["consumes"]:
            if c not in produced:
                flag("unproduced", tid, f"Consumes {c}, which no task in its Needs chain Produces")
        if PLACEHOLDER.search(" ".join([t["title"], t["run"], t["do"], *t["files"]])):
            flag("placeholder", tid, "TBD, TODO or 'as appropriate' left in the task")
        for p in t["files"]:
            if BAD_PATH.search(p) or ".." in p.split("/"):
                flag("bad-path", tid, f"{p}: use a file path relative to the repo, no wildcards")
        if t["effort"] not in EFFORTS:
            flag("bad-effort", tid, f"Effort {t['effort']}; use low, medium or high")
    waves = make_waves(tasks, width=width)
    return {"ok": not flags, "goal": head.get("Goal", ""), "suite": head.get("Suite", ""), "spec": head.get("Spec", ""),
            "tasks": tasks, "waves": waves, "flags": flags, **estimate(len(tasks), len(waves))}

def git_run(repo, *args):
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True)

def git(repo, *args) -> str:
    p = git_run(repo, *args)
    if p.returncode:
        raise Refuse(f"git {' '.join(args)} failed: {p.stderr.decode('utf-8', 'replace').strip()}")
    return p.stdout.decode("utf-8", "replace").strip()

def is_ancestor(repo, commit, head="HEAD") -> bool:
    return bool(commit) and git_run(repo, "merge-base", "--is-ancestor", commit, head).returncode == 0

def changed(repo) -> list:
    """Repo-relative paths that differ from HEAD or are untracked, minus ignored files and untracked bytecode."""
    raw = git_run(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout.decode("utf-8", "replace")
    parts, out = iter(raw.split("\0")), []
    for entry in filter(None, parts):
        out += [entry[3:]] if entry[:2] != "??" or not re.search(r"(^|/)__pycache__/|\.pyc$", entry[3:]) else []
        if entry[0] in "RC":  # a rename or copy is followed by its source path
            out.append(next(parts, ""))
    return out

def branch_of(repo) -> str:
    p = git_run(repo, "symbolic-ref", "--short", "-q", "HEAD")
    if p.returncode:
        raise Refuse("HEAD is detached; check out a branch first")
    return p.stdout.decode("utf-8").strip()

def run_cmd(cmd: str, cwd, log: Path, timeout: int):
    """Run cmd through the shell with output to log; return (exit code or None on timeout, seconds)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(f"$ {cmd}\n".encode("utf-8"))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
    with open(log, "ab") as fh:
        p = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=env, start_new_session=os.name != "nt")
        try:
            code = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:  # kill the whole process tree; a timeout is a fail
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            else:
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            code = None
    return code, round(time.monotonic() - start, 1)

def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name.replace("ı", "i")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-") or "run"

def load(run: Path) -> dict:
    if not (run / "run.json").is_file():
        raise Refuse(f"{run / 'run.json'} missing; run start first")
    state = json.loads(read_text(run / "run.json"))
    if branch_of(state["repo"]) != state["branch"]:
        raise Refuse(f"HEAD is not on {state['branch']}; switch back to it first")
    return state

def ledger(run: Path) -> dict:
    """Ledger entries per task, oldest first; a torn line is skipped."""
    by, path = {}, run / "ledger.jsonl"
    for line in read_text(path).splitlines() if path.is_file() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        by.setdefault(entry.get("task"), []).append(entry)
    return by

def cmd_lint(plan: Path, width: int):
    if not plan.is_file():
        raise Refuse(f"plan not found: {plan}")
    result = lint_text(read_text(plan), width)
    return (0 if result["ok"] else 1), result

def cmd_start(run: Path, plan: Path, repo: Path, width: int):
    code, result = cmd_lint(plan, width)
    if code:
        return code, result
    run, repo = run.resolve(), repo.resolve()
    top = git(repo, "rev-parse", "--show-toplevel")
    if not os.path.samefile(top, repo):
        raise Refuse(f"repo must be the top of a git working tree: {top}")
    run.mkdir(parents=True, exist_ok=True)
    if run.is_relative_to(repo):
        (run / ".gitignore").write_text("*\n", encoding="utf-8")  # keeps the run folder out of git
    if dirty := changed(repo):
        raise Refuse("working tree has uncommitted changes; commit or stash them first: " + ", ".join(dirty[:10]))
    old = json.loads(read_text(run / "run.json")) if (run / "run.json").is_file() else None
    branch, created = branch_of(repo), False
    if old:
        if branch != old["branch"]:
            raise Refuse(f"this run builds on {old['branch']}; switch to it first")
        base = old["base"]
    else:
        base = git(repo, "rev-parse", "HEAD")
        if branch in ("main", "master"):
            new = f"vafer-build/{slug(run.name)}"
            if git_run(repo, "rev-parse", "--verify", "-q", f"refs/heads/{new}").returncode == 0:
                raise Refuse(f"branch {new} already exists; pick another run folder name")
            git(repo, "switch", "-q", "-c", new)
            branch, created = new, True
    by = ledger(run)
    done = [t["id"] for t in result["tasks"] if by.get(t["id"]) and by[t["id"]][-1].get("status") == "pass"
            and is_ancestor(repo, by[t["id"]][-1].get("commit"))]
    state = {"repo": str(repo), "plan": str(plan.resolve()), "branch": branch, "base": base, "goal": result["goal"],
             "suite": result["suite"], "tasks": result["tasks"]}
    (run / "run.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    waves = make_waves(result["tasks"], set(done), width)
    remaining = [t for t in result["tasks"] if t["id"] not in done]
    return 0, {**result, "run": str(run), "repo": str(repo), "branch": branch, "created_branch": created,
               "base": base, "done": done, "tasks": remaining, "waves": waves, **estimate(len(remaining), len(waves))}

def cmd_gate(run: Path, ids: list, timeout: int):
    run = run.resolve()
    state = load(run)
    repo, tasks = state["repo"], {t["id"]: t for t in state["tasks"]}
    unknown = [i for i in ids if i not in tasks]
    if unknown or not ids:
        raise Refuse(f"unknown task ids: {', '.join(unknown) or '(none given)'}")
    results = []
    for tid in ids:
        t, log = tasks[tid], run / "logs" / f"{tid}.log"
        code, seconds = run_cmd(t["run"], repo, log, timeout)
        status, commit, reason = "fail", None, ("timeout" if code is None else f"exit {code}")
        if code == 0:
            now = set(changed(repo))
            mine = [f for f in t["files"] if f in now]
            steps = [("add", "--", *mine), ("commit", "-q", "--only", "-m", f"{tid}: {t['title']}", "--", *mine)]
            outs = [git_run(repo, *s) for s in steps] if mine else []
            with open(log, "ab") as fh:
                fh.write(b"".join(p.stdout + p.stderr for p in outs))
            kept = [e["commit"] for e in ledger(run).get(tid, []) if e.get("status") == "pass"
                    and is_ancestor(repo, e.get("commit"))]  # a rerun of a gate whose report was lost
            if not mine and not kept:
                reason = "the Run line passed but no declared file changed"
            elif all(p.returncode == 0 for p in outs):
                status, commit, reason = "pass", (git(repo, "rev-parse", "HEAD") if mine else kept[-1]), None
            else:
                reason = "git add or commit failed; see the log"
        entry = {"task": tid, "status": status, "commit": commit, "cmd": t["run"], "exit": code, "seconds": seconds,
                 **({"reason": reason} if reason else {})}
        with open(run / "ledger.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        tail = "\n".join(read_text(log).splitlines()[-TAIL:])
        results.append({**entry, "log": str(log), **({"tail": tail} if status == "fail" else {})})
    declared = {f for tid in ids for f in tasks[tid]["files"]}
    failed = [r["task"] for r in results if r["status"] == "fail"]
    return (1 if failed else 0), {"ok": not failed, "results": results, "failed": failed,
                                  "passed": [r["task"] for r in results if r["status"] == "pass"],
                                  "stray": sorted(set(changed(repo)) - declared)}

def cmd_package(run: Path, timeout: int):
    run = run.resolve()
    state = load(run)
    repo, base = state["repo"], state["base"]
    head = git(repo, "rev-parse", "HEAD")
    if head == base:
        raise Refuse("nothing to package: HEAD is still at base")
    if not is_ancestor(repo, base, head):
        raise Refuse(f"HEAD {head[:10]} does not descend from base {base[:10]}")
    rng = f"{base}..{head}"
    (run / "diff.patch").write_bytes(git_run(repo, *DIFF, rng).stdout)
    (run / "stat.txt").write_text(git(repo, *DIFF, "--stat", rng) + "\n", encoding="utf-8")
    log = run / "logs" / "suite.log"
    code, seconds = run_cmd(state["suite"], repo, log, timeout)
    lines = [x for x in read_text(log).splitlines() if x.strip()]
    suite = {"cmd": state["suite"], "exit": code, "seconds": seconds, "last_line": lines[-1] if lines else "",
             "log": str(log), "uncommitted": changed(repo)}  # the suite ran on these too, not only on HEAD
    (run / "suite.json").write_text(json.dumps({**suite, "head": head}, ensure_ascii=False), encoding="utf-8")
    return 0, {"ok": True, "diff": str(run / "diff.patch"), "stat": str(run / "stat.txt"),
               "commits": int(git(repo, "rev-list", "--count", rng)),
               "files": len(git(repo, "diff", "--name-only", rng).splitlines()), "suite": suite}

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

def review_findings(run: Path, repo: str, ranges: dict):
    try:
        review = json.loads(read_text(run / "review.json"))
    except (OSError, ValueError):
        return [], 0, []
    review = review if isinstance(review, dict) else {}  # a reviewer can write any JSON
    kept, dropped = {}, 0
    for f in review.get("findings") if isinstance(review.get("findings"), list) else []:
        f = f if isinstance(f, dict) else {}  # a finding that is not an object has no place: dropped
        name = norm_path(str(f.get("file", "")))
        if Path(name).is_absolute() and Path(name).resolve().is_relative_to(repo):
            name = Path(name).resolve().relative_to(repo).as_posix()
        m = re.match(r"\s*(\d+)", str(f.get("line", "")))
        if not m or not any(a <= int(m[1]) <= b for a, b in ranges.get(name, [])):
            dropped += 1
            continue
        one = kept.setdefault((name, int(m[1])), {**f, "file": name, "line": int(m[1]), "merged": 0})
        one["merged"] += 1  # findings on one file:line become one, at the highest severity given
        one["severity"] = max(one.get("severity"), f.get("severity"), key=lambda s: RANK.get(str(s).lower(), 0))
    return list(kept.values()), dropped, review.get("declined") or []

def cmd_status(run: Path):
    run = run.resolve()
    state = load(run)
    repo, by = state["repo"], ledger(run)
    groups = {"done": [], "failed": [], "parked": [], "skipped": []}
    for t in state["tasks"]:
        entries = by.get(t["id"], [])
        fails = sum(e.get("status") == "fail" for e in entries)
        if entries and entries[-1].get("status") == "pass" and is_ancestor(repo, entries[-1].get("commit")):
            groups["done"].append(t["id"])
        else:
            groups["parked" if fails >= 2 else "failed" if fails else "skipped"].append(t["id"])
    head = git(repo, "rev-parse", "HEAD")
    suite = json.loads(read_text(run / "suite.json")) if (run / "suite.json").is_file() else {}
    suite_state = ("not run" if not suite else "stale" if suite.get("head") != head
                   else "pass" if suite.get("exit") == 0 else "fail")
    findings, dropped, declined = review_findings(run, repo, hunks(repo, state["base"]))
    k = len(suite.get("uncommitted") or []) if suite_state in ("pass", "fail") else 0
    rest = ", ".join(f"{len(v)} {k}" for k, v in groups.items() if k != "done" and v)
    line = (f"vafer:build {len(groups['done'])}/{len(state['tasks'])} tasks done" + (f" ({rest})" if rest else "")
            + f", suite {suite_state}" + (f" ({k} uncommitted file{'s' if k > 1 else ''} in the tree)" if k else "")
            + f", {len(findings)} finding{'s' if len(findings) != 1 else ''}"
            + (f" ({dropped} outside the diff dropped)" if dropped else ""))
    commits = int(git(repo, "rev-list", "--count", f"{state['base']}..HEAD")) if is_ancestor(repo, state["base"]) else 0
    return (1 if suite_state == "fail" else 0), {
        "ok": suite_state != "fail", "line": line, **groups, "suite": suite_state, "branch": state["branch"],
        "base": state["base"], "head": head, "commits": commits, "findings": findings, "dropped": dropped,
        "declined": declined}

def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to a legacy code page
    parser = Parser(prog="vafer_build.py", description="Gate a vafer:build plan task by task.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, places in (("lint", ("plan",)), ("start", ("run", "plan", "repo")), ("gate", ("run",)),
                         ("package", ("run",)), ("status", ("run",))):
        p = sub.add_parser(name)
        for place in places:
            p.add_argument(place, type=Path)
        if name in ("lint", "start"):
            p.add_argument("--width", type=int, default=WIDTH)
        if name in ("gate", "package"):
            p.add_argument("--timeout", type=int, default=600 if name == "gate" else 1800)
    sub.choices["gate"].add_argument("--tasks", required=True)
    try:
        a = parser.parse_args(argv)
        code, out = {"lint": lambda: cmd_lint(a.plan, a.width),
                     "start": lambda: cmd_start(a.run, a.plan, a.repo, a.width),
                     "gate": lambda: cmd_gate(a.run, items(a.tasks, r"[,;\s]+"), a.timeout),
                     "package": lambda: cmd_package(a.run, a.timeout), "status": lambda: cmd_status(a.run)}[a.cmd]()
    except Refuse as exc:
        code, out = 2, {"ok": False, "error": str(exc)}
    print(json.dumps(out, ensure_ascii=False))
    return code

if __name__ == "__main__":
    sys.exit(main())
