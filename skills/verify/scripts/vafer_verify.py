#!/usr/bin/env python
"""Test runner for standalone changes and delivery checks for VAFER Build."""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time

from vafer_workspace import FIX, output_dir, prepare_output
from pathlib import Path

def run_cmd(cmd, cwd, log: Path, timeout: int):
    """Run cmd through the shell with output to log; return (exit code or None on timeout, seconds).
    A list of commands runs until one fails: each starts in cwd in a shell of its own, all share the log and the timeout."""
    cmds = [cmd] if isinstance(cmd, str) else cmd
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(f"$ {' && '.join(cmds)}\n".encode("utf-8"))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
    with open(log, "ab") as fh:
        for line in cmds:
            p = subprocess.Popen(line, shell=True, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 env=env, start_new_session=os.name != "nt")
            try:
                code = p.wait(timeout=max(0, start + timeout - time.monotonic()))
            except subprocess.TimeoutExpired:  # kill the whole process tree; a timeout is a fail
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
                else:
                    os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                code = None
            if code != 0:
                break
    return code, round(time.monotonic() - start, 1)


EMPTY = re.compile(r"^\s*(?:Ran 0 tests?\b|no tests? (?:ran|found|collected|discovered)\b|"
                   r"collected 0 items?\b|# tests 0\b|0 passing\b)", re.I | re.M)


CARGO = re.compile(r"^test result: (?:ok|FAILED)\. (\d+) passed; (\d+) failed; (\d+) ignored;", re.M)


def test_result(log, code):
    """A runner can exit zero without discovering a single test."""
    output = log.read_bytes().decode("utf-8", "replace").partition("\n")[2]
    output = re.sub(r"\x1b\[[0-9;]*m", "", output)
    targets = CARGO.findall(output)
    if targets:
        if code != 0 or any(int(failed) for _, failed, _ in targets):
            return "FAIL"
        return "PASS" if any(int(passed) for passed, _, _ in targets) else "INCOMPLETE"
    if code == 0 and re.search(r"^running 0 tests?\s*$", output, re.M):
        return "INCOMPLETE"
    if code in (0, 5) and EMPTY.search(output):
        return "INCOMPLETE"
    ran, skipped = (sum(map(int, re.findall(found, output, re.M))) for found in  # one command can start several runs
                    (r"^Ran (\d+) tests? in ", r"^OK \(skipped=(\d+)\)"))
    if code == 0 and ran and ran == skipped:
        return "INCOMPLETE"
    return "PASS" if code == 0 else "FAIL"


def read_record(path):
    try:
        value = json.loads(path.read_bytes().decode("utf-8-sig"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def save_report(run, report):
    report["ok"] = report["result"] == "PASS"
    path = run / "verify.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return (0 if report["ok"] else 1), report


def review_state(review, head, dropped):
    if not review:
        return "missing or invalid"
    if review.get("head") != head:
        return "stale"
    findings, declined = review.get("findings"), review.get("declined", [])
    if not isinstance(findings, list) or not isinstance(declined, list) or dropped:
        return "invalid"
    if not isinstance(review.get("criteria", {}), dict) or not isinstance(review.get("proof", {}), dict):
        return "invalid"
    if not all(isinstance(d, str) for d in declined):
        return "invalid"
    for f in findings:
        if not isinstance(f, dict) or f.get("severity") not in ("low", "medium", "high"):
            return "invalid"
        if not all(isinstance(f.get(k), str) and f[k].strip() for k in ("file", "claim", "evidence")):
            return "invalid"
        if type(f.get("line")) is not int or f["line"] < 1:
            return "invalid"
    return "current"


def judged(items, ids):
    """The ids a reviewer confirmed with evidence, and those found wanting."""
    items = {i: items[i] for i in ids if isinstance(items.get(i), dict)}
    met = [i for i, x in items.items() if x.get("met") is True and isinstance(x.get("evidence"), str) and x["evidence"].strip()]
    return met, [i for i, x in items.items() if x.get("met") is False]


def suite_state(state, head, suite):
    """What the recorded suite run says about this commit."""
    if not suite:
        return "not run"
    if (suite.get("head") != head or suite.get("after_head") != head or suite.get("cmd") != state["suite"]
            or suite.get("fingerprint") != state.get("fingerprint")):
        return "stale"
    if suite.get("result") == "FAIL" or (type(suite.get("exit")) is int and suite["exit"] != 0
                                         and suite.get("result") != "INCOMPLETE"):
        return "fail"
    return "pass" if suite.get("result") == "PASS" and type(suite.get("exit")) is int and suite["exit"] == 0 else "incomplete"


def on_commit_alone(suite):
    """No uncommitted file was there before or after the suite ran."""
    return suite.get("before") == [] and suite.get("uncommitted") == []


def assess_build(state, head, groups, inputs_current, suite, review, dropped, dirty, proof):
    """Only fresh, complete evidence can authorize delivery. Never run project commands here."""
    failures, missing = [], []
    if not inputs_current:
        missing.append("plan or spec changed or unverified")
    if (set(groups["failed"] + groups["parked"]) - set(groups.get("incomplete", []))):
        failures.append("failed or parked tasks")
    if not state["tasks"] or len(groups["done"]) != len(state["tasks"]):
        missing.append("incomplete tasks or missing commits")
    if dirty:
        missing.append("working tree is dirty")

    ran = suite_state(state, head, suite)
    if ran == "fail":
        failures.append("suite failed")
    elif ran != "pass":
        missing.append("suite " + ran)
    if suite and not on_commit_alone(suite):
        missing.append("clean tree before and after suite required")

    reviewed = review_state(review, head, dropped)
    if reviewed != "current":
        missing.append("review " + reviewed)
    if review.get("head") == head and isinstance(review.get("findings"), list):
        if any(isinstance(f, dict) and f.get("severity") == "high" for f in review["findings"]):
            failures.append("open high severity finding")

    ids = state.get("criteria", [])
    mapped = {ac for task in state["tasks"] if task["id"] in groups["done"] for ac in task.get("covers", [])}
    verdicts = review if reviewed == "current" else {}
    met, unmet = judged(verdicts.get("criteria", {}), ids)
    met = [ac for ac in met if ac in mapped]
    failures += [f"{ac} not met" for ac in unmet]
    if len(met) != len(ids):
        missing.append("unverified criteria: " + ", ".join(ac for ac in ids if ac not in met))
    accepted, refused = judged(verdicts.get("proof", {}), [*(task["id"] for task in state["tasks"]), FIX])
    failures += [f"the reviewer rejects the proof of {tid}" for tid in refused]
    if unread := [f"{tid} ({reason})" for tid, reason in proof["weak"].items() if tid not in accepted + refused]:
        missing.append("a reviewer has to read the test of " + ", ".join(unread))
    return {"result": "FAIL" if failures else "INCOMPLETE" if missing else "PASS",
            "scope": "build", "reasons": failures + missing, "suite": ran, "review": reviewed,
            "dirty": dirty, "criteria": {"met": met, "total": len(ids)}}


def standalone(repo, run, scope, command, timeout):
    if not repo.is_dir():
        raise ValueError("project folder not found")
    run = output_dir(repo, run, standalone=True)
    if (run / "run.json").exists():
        raise ValueError("use build status for a Build run, choose another output folder")
    if scope not in ("full", "targeted"):
        raise ValueError("invalid verification scope")
    log = run / "logs" / (scope + ".log")
    prior = {}
    if (run / "verify.json").exists():
        prior = read_record(run / "verify.json")
        if prior.get("repo") != str(repo) or prior.get("scope") != scope or "cmd" not in prior:
            raise ValueError("existing report is not a matching standalone verification")
    if (log.parent.exists() and not log.parent.is_dir()) or (log.exists() and str(log) not in (prior.get("log"), prior.get("previous_log"))):
        raise ValueError("existing log has no matching verification record, use a fresh folder")
    prepare_output(run, scope=scope)
    report = {"scope": scope, "cmd": command, "repo": str(repo), "reasons": []}
    if not command.strip():
        report.update(result="INCOMPLETE", reasons=["no applicable test command found"])
        if log.exists():
            report["previous_log"] = str(log)
    else:
        code, seconds = run_cmd(command, repo, log, timeout)
        result = test_result(log, code)
        report.update(result=result, exit=code, seconds=seconds, log=str(log))
        if result != "PASS":
            report["reasons"].append("no tests executed" if result == "INCOMPLETE" else
                                     "timeout" if code is None else f"test command exited {code}")
    return save_report(run, report)


def main():
    parser = argparse.ArgumentParser(description="Verify changes outside a VAFER Build run.")
    parser.add_argument("repo", type=Path)
    parser.add_argument("run", type=Path, help="folder for verify.json and logs")
    parser.add_argument("--scope", choices=("targeted", "full"), default="targeted")
    parser.add_argument("--command", default="", help="trusted test command chosen for this scope")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    try:
        code, out = standalone(args.repo.resolve(), args.run, args.scope, args.command, args.timeout)
    except (OSError, ValueError) as exc:
        code, out = 2, {"ok": False, "result": "INCOMPLETE", "error": str(exc)}
    print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
