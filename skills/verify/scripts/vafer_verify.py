#!/usr/bin/env python
"""Test runner for standalone changes and delivery checks for VAFER Build."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

from itertools import count
from pathlib import Path

from vafer_workspace import FIX, output_dir, prepare_output

TAIL = 30  # the lines of output that a report repeats


def run_cmd(cmd, cwd, log: Path, timeout: int):
    """Run cmd through the shell with output to log; return (exit code or None on timeout, seconds).
    A list of commands runs until one fails: each starts in cwd in a shell of its own, all share the log and the timeout."""
    cmds = [cmd] if isinstance(cmd, str) else cmd
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_bytes(f"$ {' && '.join(cmds)}\n".encode("utf-8"))
    with open(log, "ab") as fh:
        return run_into(fh, cmds, cwd, timeout)


def run_into(fh, cmds, cwd, timeout: int):
    """What run_cmd does, with the output going to an open file."""
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    start = time.monotonic()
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


def patient(step):
    """Windows refuses to touch a file while a dying test process or a scanner still holds it."""
    for wait in (0.1, 0.2, 0.4, 0.8, 1.5, None):
        try:
            return step()
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


def remove_empty(folder, root, stay=()):
    """Remove this folder and those above it below root, as far as they are empty and stay does not hold them. Git keeps no
    empty folder, and Python would import one as a package."""
    for path in (folder, *folder.parents):
        if path == root or path in stay:
            return
        try:
            path.rmdir()
        except OSError:
            return


def same_file(a, b) -> bool:
    if a.is_symlink() or b.is_symlink():
        return a.is_symlink() and b.is_symlink() and os.readlink(a) == os.readlink(b)
    return a.is_file() and b.is_file() and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()


def numbered(path, fits):
    """This path, or path.2, path.3 and so on: the first one where nothing is yet or that fits."""
    spots = (path if n == 1 else path.with_name(f"{path.name}.{n}") for n in count(1))
    return next(spot for spot in spots if not os.path.lexists(spot) or fits(spot))


def set_aside(repo, names, folder, stay=(), moved=None) -> list:
    """Move these files of the project into folder, each under its relative path, and remove the folders that are empty
    then, except those in stay. An earlier copy stays: the same content is kept once, another one gets a number. Returns
    the list moved with the names added to it. Refuses with the name of a file that cannot be moved."""
    root, moved = Path(repo).resolve(), [] if moved is None else moved
    for name in names:
        path = root / name

        def move():
            target = folder
            *above, last = name.rstrip("/").split("/")  # git ends the name of another repository with a slash
            for part in above:
                target = numbered(target / part, lambda spot: spot.is_dir() and not spot.is_symlink())
            target = numbered(target / last, lambda spot: same_file(path, spot))
            if os.path.lexists(target):
                make_writable(path)
                path.unlink()
                return
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(path, target)
        try:
            if path.parent.resolve() != path.parent:
                raise OSError("its folder is a link")
            if not os.path.lexists(path):  # a process that was still ending has removed it
                continue
            patient(move)
        except OSError as exc:
            raise ValueError(f"cannot move {name}, which a command left behind, out of the project: {exc}") from exc
        moved.append(name)
        remove_empty(path.parent, root, stay)
    return moved


def make_writable(path):
    if not path.is_symlink():
        path.chmod(stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR)


# How test runners sum up a run: the summary, the numbers in it that count executed tests, and those of skipped tests
# among them. A word in place of a number stands for one test, no pattern for none. A summary starts its line, so a
# sentence that quotes one is none.
SUMMARIES = [(re.compile(line, re.M), ran, skipped) for line, ran, skipped in (
    # nothing found or nothing matching, in the words of many runners
    (r"^[ \t]*(?i:no tests? (?:ran|found|collected|discovered)|collected 0 items?|Ran 0 tests?)\b", None, None),
    (r"^running 0 tests?[ \t]*$", None, None),  # cargo
    (r"^No (?:test files found, exiting|tests executed!|tests were found!!!|examples found\.)", None, None),
    (r"^No test (?:matches the given testcase filter|is available in)\b", None, None),  # dotnet
    (r"^(?:\[\w+\] +)?(?:No tests to run|Tests are skipped)\.", None, None),  # maven
    (r"^\?[ \t]+\S+[ \t]+\[no test files\]", None, None),  # go
    (r"^(?:=+ )?\d+(?:/\d+)? tests? collected\b.* in [\d.]+s\b", None, None),  # pytest --collect-only
    # unittest, where the parts of a test count as skipped too
    (r"^[ \t]*Ran \d+ tests? in .*(?:\s+^(?:OK|FAILED)\b.*)?", r"Ran (\d+)", r"skipped=(\d+)"),
    # pytest
    (r"^(?:=+ )?(?=.*\b\d+ (?:passed|failed|skipped|deselected|xfailed|xpassed)\b)\d+ [a-z]+(?: [a-z]+)?"
     r"(?:, \d+ [a-z]+(?: [a-z]+)?)* in [\d.]+s\b", r"(\d+) (?:passed|failed|xfailed|xpassed)\b", None),
    # cargo
    (r"^test result: (?:ok|FAILED)\. \d+ passed; \d+ failed;", r"(\d+) (?:passed|failed)", None),
    # jest, vitest
    (r"^Tests: +(?:0 total|(?:\d+ (?:failed|skipped|todo|passed), )+\d+ total)$", r"(\d+) (?:passed|failed)", None),
    (r"^ +Tests  +(?:no tests$|\d+ (?:failed|expected fail|passed|skipped|todo)\b.*\(\d+\)$)",
     r"(\d+) (?:passed|failed|expected fail)\b", None),
    # playwright: from its first line to its last count, for the tests can print anything in between
    (r"^Running \d+ tests? using \d+ workers?(?:, shard .*)?$(?:\n(?!Running \d+ tests? using ).*)*"
     r"\n  \d+ (?:failed|interrupted|flaky|skipped|did not run|passed \([\d.]+[a-z]+\))$",
     r"(?m)^  (\d+) (?:failed|interrupted|flaky|passed \([\d.]+[a-z]+\))$", None),
    # bun
    (r"^ \d+ (?:pass|skip|todo|fail)\n(?: .*\n)*Ran \d+ tests? across \d+ files?\b", r"(?m)^ (\d+) (?:pass|fail)$", None),
    # node
    (r"^[ \t]*(?:ℹ|#)[ \t]+(?:tests[ \t]+0|pass[ \t]+\d+|fail[ \t]+[1-9]\d*)$", r"(?:pass|fail)[ \t]+(\d+)", None),
    # mocha
    (r"^[ \t]*(?:\d+ passing|[1-9]\d* failing)\b(?: \(\w+\))?$", r"(\d+) ", None),
    # go
    (r"^ok[ \t]+\S+[ \t]+(?:\(cached\)|[\d.]+s\b).*", r"^(ok)(?!.*\[no tests to run\])", None),
    # dotnet: one line per project, the detailed form, and its line of passed tests alone
    (r"^(?:Passed|Failed|Skipped)! +- +Failed: .*", r"(?:Passed|Failed): +(\d+)", None),
    (r"^Total tests: \d+(?:\n[ \t]+(?:Passed|Failed|Skipped): +\d+)*", r"tests: (\d+)", r"Skipped: +(\d+)"),
    (r"^[ \t]*Passed: +\d+$", r"(\d+)", None),
    # maven
    (r"^(?:\[\w+\] +)?Tests run: \d+, .*", r"run: (\d+)", r"Skipped: (\d+)"),
    # rspec
    (r"^\d+ examples?, \d+ failures?\b.*", r"(\d+) examples?", r"(\d+) pending"),
    # phpunit
    (r"^OK \(\d+ tests?\b.*\)$", r"(\d+) tests?", None),
    (r"^Tests: \d+, Assertions: .*", r"Tests: (\d+)", r"Skipped: (\d+)"),
    # deno
    (r"^(?:ok|FAILED) \| \d+ passed\b.*", r"(\d+) (?:passed|failed)", None),
    # ctest
    (r"^[ \t]*\d+/\d+ Test +#\d+: .*", r"^(?!.*\*\*\*(?:Skipped|Not Run)).*?(Test)", None),
    (r"^\d+% tests passed, \d+ tests? failed out of 0$", None, None),
)]


def executed(output):
    """The number of tests that ran, as the summaries in the output count them. None without a known summary."""
    counts = []
    for line, *patterns in SUMMARIES:
        for found in line.finditer(output):
            ran, skipped = (sum(int(n) if n.isdigit() else 1 for n in re.findall(p, found[0])) if p else 0 for p in patterns)
            counts.append(ran - skipped if skipped <= ran else ran)  # more parts were skipped than there are tests
    return sum(counts) if counts else None


def plain(output):
    """The output without the control sequences of a terminal, such as colours and cursor moves."""
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)


def judge(output, code):
    """The result of a test command from its output and exit code. A runner can exit zero without running a single test."""
    output = plain(output).replace("\r\n", "\n")
    if code in (0, 5) and executed(output) == 0:
        return "INCOMPLETE"
    if re.search(r"^test result: .* [1-9]\d* failed;", output, re.M):  # cargo, inside a command that hides its exit code
        return "FAIL"
    return "PASS" if code == 0 else "FAIL"


def test_result(log, code):
    return judge(log.read_bytes().decode("utf-8", "replace").partition("\n")[2], code)  # the first line is the command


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


def without_folder(repo, scope, command, timeout):
    """A check that leaves no file anywhere: its report has the end of the output in place of a log."""
    report = {"scope": scope, "cmd": command, "repo": str(repo), "reasons": []}
    if command.strip():
        with tempfile.TemporaryFile() as fh:  # it is gone when its last user has ended, whatever happens here
            code, seconds = run_into(fh, [command], repo, timeout)
            fh.seek(0)
            output = fh.read().decode("utf-8", "replace")
        conclude(report, judge(output, code), code, seconds)
        report["tail"] = "\n".join(output.splitlines()[-TAIL:])
    else:
        conclude(report)
    report["ok"] = report["result"] == "PASS"
    return (0 if report["ok"] else 1), report


def conclude(report, result="INCOMPLETE", *ran):
    """Enter the result, and the exit code and seconds of a command that ran."""
    report["result"] = result
    if not ran:
        report["reasons"].append("no applicable test command found")
        return
    report["exit"], report["seconds"] = ran
    if result != "PASS":
        report["reasons"].append("no tests executed" if result == "INCOMPLETE" else
                                 "timeout" if ran[0] is None else f"test command exited {ran[0]}")


def standalone(repo, run, scope, command, timeout):
    if not repo.is_dir():
        raise ValueError("project folder not found")
    if run is None:
        return without_folder(repo, scope, command, timeout)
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
        conclude(report)
        if log.exists():
            report["previous_log"] = str(log)
    else:
        code, seconds = run_cmd(command, repo, log, timeout)
        conclude(report, test_result(log, code), code, seconds)
        report["log"] = str(log)
    return save_report(run, report)


def main():
    parser = argparse.ArgumentParser(description="Verify changes outside a VAFER Build run.")
    parser.add_argument("repo", type=Path)
    parser.add_argument("run", type=Path, nargs="?",
                        help="folder for verify.json and logs; without it nothing is written and the report has the end of the output")
    parser.add_argument("--scope", choices=("targeted", "full"), default="targeted")
    parser.add_argument("--command", default="", help="trusted test command chosen for this scope")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_intermixed_args()  # the folder may stand behind the options
    try:
        code, out = standalone(args.repo.resolve(), args.run, args.scope, args.command, args.timeout)
    except (OSError, ValueError) as exc:
        code, out = 2, {"ok": False, "result": "INCOMPLETE", "error": str(exc)}
    print(json.dumps(out, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
