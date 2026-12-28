"""The open points of a branch review are corrected once: status counts them, gate --fix proves and commits one correction, in at most two attempts."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import test_build as build

_built = {}  # finished runs by variant, built once: (copy of the repository, the path it was built at)
setUpModule = build.setUpModule


def tearDownModule():
    build.tearDownModule()
    for folder, _ in _built.values():
        shutil.rmtree(folder.parent, ignore_errors=True)
    _built.clear()


SUITE = "python -m unittest discover -s tests"
SPEC = """# Prices

## Acceptance

- AC1: net() takes ten off.
- AC2: tax() is a fifth.
"""


def plan(extra=""):
    return f"""Goal: Compute prices
Suite: {SUITE}
Spec: spec.md

## T1: Take ten off
Files: price.py, tests/test_price.py{extra}
Covers: AC1
Run: {SUITE} -p test_price.py
Do: Test it, then write it.

## T2: Add the tax
Files: tax.py, tests/test_tax.py
Covers: AC2
Run: {SUITE} -p test_tax.py
Do: Test it, then write it.
"""


def case(name, module, line):
    return (f"import unittest\nimport {module}\n\n\nclass {name}(unittest.TestCase):\n    def test_{module}(self):\n"
            f"        self.{line}\n")


NET = "def net(price):\n    return price - 10\n"
NET_FIXED = "def net(price):\n    return max(0, price - 10)\n"
TAX = "def tax(amount):\n    return amount // 5\n"
TAX_FIXED = "def tax(amount):\n    return max(0, amount) // 5\n"
TEST_PRICE = case("Price", "price", "assertEqual(price.net(50), 40)")
TEST_TAX = case("Tax", "tax", "assertEqual(tax.tax(100), 20)")
SEES_PRICE = TEST_PRICE + "        self.assertEqual(price.net(5), 0)\n"
SEES_TAX = TEST_TAX + "        self.assertEqual(tax.tax(-5), 0)\n"
WORK = {"T1": {"price.py": NET, "tests/test_price.py": TEST_PRICE}, "T2": {"tax.py": TAX, "tests/test_tax.py": TEST_TAX}}
CORRECTION = {"price.py": NET_FIXED, "tests/test_price.py": SEES_PRICE}
FINDING = {"file": "price.py", "line": 2, "severity": "high", "claim": "A price below ten\nturns negative.",
           "evidence": "net(5) returns -5"}
CRITERIA = {"AC1": {"met": True, "evidence": "tests/test_price.py:7"}, "AC2": {"met": True, "evidence": "tests/test_tax.py:7"}}
VACUOUS = "passes without the change"


class FixCase(build.RepoCase):
    """A finished run of two tasks whose tests prove something, packaged and ready for the branch review."""

    def ready(self, extra="", before=None):
        self.repo = self.repo.resolve()
        self.run = self.repo / self.run.relative_to(self.run.parents[2])
        key = extra, json.dumps(before)
        if key not in _built:
            self.build(extra, before)
            folder = Path(tempfile.mkdtemp(prefix="vafer-built-")) / "repo"
            _built[key] = shutil.copytree(self.repo, folder), self.repo
        else:
            folder, old = _built[key]
            self.repo = self.repo.with_name("copy ş")
            self.run = self.repo / self.run.relative_to(self.run.parents[2])
            shutil.copytree(folder, self.repo)
            for path in self.run.glob("*.json*"):  # these records hold absolute paths
                text = path.read_text(encoding="utf-8")
                path.write_text(text.replace(json.dumps(str(old), ensure_ascii=False)[1:-1],
                                             json.dumps(str(self.repo), ensure_ascii=False)[1:-1]), encoding="utf-8")
        self.head = self.old = build.git(self.repo, "rev-parse", "HEAD")
        self.notes, self.patch = (self.run / f"logs/R1-{name}" for name in ("notes.md", "parked.patch"))

    def build(self, extra, before):
        for name, text in (before or {}).items():
            self.write(name, text)
            build.git(self.repo, "add", name)
        if before:
            build.git(self.repo, "commit", "-q", "-m", "before")
        self.run.mkdir(parents=True)
        (self.run / "spec.md").write_text(SPEC, encoding="utf-8")
        code, out = self.start(plan(extra))
        self.assertEqual(code, 0, out)
        for tid, files in WORK.items():
            self.put(files)
            code, out = self.cli("gate", self.run, "--tasks", tid)
            self.assertEqual((code, out.get("passed")), (0, [tid]), out)
        self.package()

    def put(self, files):
        for name, text in files.items():
            self.write(name, text)

    def package(self):
        out = self.cli("package", self.run)[1]
        self.head = out["head"]
        return out

    def review(self, *findings, **fields):
        record = {"head": self.head, "criteria": CRITERIA, "proof": {}, "findings": list(findings), "declined": [], **fields}
        (self.run / "review.json").write_text(json.dumps(record), encoding="utf-8")
        return self.status()

    def status(self):
        return self.cli("status", self.run)[1]

    def fix(self, *extra):
        code, out = self.cli("gate", self.run, "--fix", *extra)
        return code, out, (out.get("results") or [None])[0]

    def brief(self, role, code=0):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(build.vb.main(["brief", str(self.run), role]), code, buf.getvalue())
        return buf.getvalue() if not code else json.loads(buf.getvalue())["error"]

    def card(self):
        return (self.run / "card.md").read_text(encoding="utf-8")

    def state(self):
        return build.git(self.repo, "rev-parse", "HEAD"), build.git(self.repo, "status", "--porcelain", "-uall")

    def command(self, *rest):
        return " ".join([f'python "{build.SCRIPT.as_posix()}" {rest[0]} "{self.run.resolve().as_posix()}"', *rest[1:]])

    def failed_once(self):
        """A run whose review had one finding and whose first attempt at the correction has no test."""
        self.ready()
        before = self.review(FINDING)
        self.write("price.py", NET_FIXED)
        code, out, entry = self.fix()
        self.assertEqual((code, out["failed"]), (1, ["R1"]), out)
        return before, entry

    def corrected(self, files=None):
        """A run whose review had one finding and whose correction is committed."""
        self.ready()
        self.review(FINDING)
        self.put(files or CORRECTION)
        self.notes.write_text("solved: test_price\n", encoding="utf-8")
        code, out, entry = self.fix()
        self.assertEqual((code, out.get("passed")), (0, ["R1"]), out)
        return entry


class ToFixTest(FixCase):
    def test_status_counts_what_a_correction_has_to_solve(self):
        self.ready()
        self.assertEqual(self.status()["to_fix"], 0)  # not reviewed yet
        medium, low = ({**FINDING, "severity": s} for s in ("medium", "low"))
        unmet = {**CRITERIA, "AC2": {"met": False, "evidence": "nothing compares it"}}
        weak = {"T1": {"met": False, "evidence": "compares nothing"}}
        for findings, fields, count in (([FINDING], {}, 1), ([medium], {}, 1), ([low], {}, 0), ([], {"criteria": unmet}, 1),
                                        ([], {"proof": weak}, 1), ([FINDING, low], {"criteria": unmet, "proof": weak}, 3),
                                        ([FINDING, {**medium, "claim": "Another one."}], {}, 2),  # on the same line
                                        ([FINDING], {"head": "old"}, 0), ([FINDING, {**low, "line": 400}], {}, 0)):
            with self.subTest(findings=findings, **fields):
                self.assertEqual(self.review(*findings, **fields)["to_fix"], count)
        self.review(FINDING)
        self.write("price.py", NET_FIXED)  # the count holds while the correction is being written
        self.assertEqual(self.status()["to_fix"], 1)
        build.git(self.repo, "restore", "price.py")
        self.assertEqual(self.fix("--blocked")[0], 1)
        self.assertEqual(self.status()["to_fix"], 0)

    def test_a_failed_suite_counts_when_it_ran_on_the_commit_alone(self):
        self.ready(before={"price.py": "def net(price):\n    return price\n",
                           "tests/test_total.py": case("Total", "price", "assertGreaterEqual(price.net(5), 0)")})
        out = self.review()
        self.assertEqual((out["suite"], out["to_fix"]), ("fail", 1))
        self.assertIn(f"The suite failed: {SUITE} · ", self.brief("fix"))
        self.write("scratch.txt", "x")
        self.package()
        self.assertEqual(self.review()["to_fix"], 0)

    def test_nothing_counts_while_a_task_is_open(self):
        self.ready()
        ledger = self.run / "ledger.jsonl"
        lines = ledger.read_text(encoding="utf-8").splitlines(keepends=True)
        failed = json.dumps({"task": "T2", "status": "fail", "result": "FAIL", "commit": None}) + "\n"
        for more in ([], [failed], [failed] * 2):  # skipped, failed, parked
            ledger.write_text("".join([lines[0], *more]), encoding="utf-8")
            out = self.review(FINDING)
            self.assertEqual((out["done"], out["to_fix"]), (["T1"], 0))
            self.assertIn("T2", self.brief("fix", 2))


class FixBriefTest(FixCase):
    def test_it_lists_the_points_the_files_and_the_gate(self):
        self.ready()
        unmet = {**CRITERIA, "AC2": {"met": False, "evidence": "nothing compares it"}}
        self.review(FINDING, {**FINDING, "severity": "low", "claim": "Unclear name."}, criteria=unmet,
                    proof={"T1": {"met": False, "evidence": "compares nothing"}})
        text = self.brief("fix")
        run = self.run.resolve().as_posix()
        for part in ("\n- high · price.py:2 · A price below ten turns negative. · net(5) returns -5\n",
                     "\n- AC2 is not met: tax() is a fifth. · nothing compares it\n",
                     "\n- The test of T1 Take ten off is not good enough · compares nothing\n",
                     ": price.py, tests/test_price.py, tax.py, tests/test_tax.py\n", f"Plan: {run}/plan.md\n",
                     f"Spec: {run}/spec.md\n", f"into {run}/logs/R1-notes.md:", f"\n    {self.command('gate', '--fix')}\n"):
            self.assertIn(part, text)
        for part in ("Unclear name", "{{", "\n\n\n"):
            self.assertNotIn(part, text)
        self.assertEqual(self.state(), (self.old, ""))
        self.write("notes.txt", "mine\n")
        self.assertIn("notes.txt", self.brief("fix", 2))

    def test_it_refuses_when_nothing_is_to_fix(self):
        self.ready()
        for findings, fields in (([], {}), ([{**FINDING, "severity": "low"}], {}), ([FINDING], {"head": "old"})):
            self.review(*findings, **fields)
            self.assertIn("nothing to fix", self.brief("fix", 2))
        self.review(FINDING)
        self.fix("--blocked")
        self.assertIn("nothing to fix", self.brief("fix", 2))


class FixGateTest(FixCase):
    def test_a_proven_correction_is_one_commit_and_needs_a_new_review(self):
        entry = self.corrected()
        self.assertEqual(build.git(self.repo, "log", "--format=%s", f"{self.old}..HEAD"), "R1: Fix review findings")
        self.assertEqual(self.committed(), ["price.py", "tests/test_price.py"])
        line = self.ledger()[-1]
        self.assertEqual((line["task"], line["status"], line["proof"]["result"], line["proof"]["reason"]),
                         ("R1", "pass", "proven", "AssertionError: -5 != 0"))
        self.assertEqual((line["cmd"], line["commit"]), (f"{SUITE} -p test_price.py", self.state()[0]))
        self.assertEqual((entry["commit"], self.state()[1]), (line["commit"], ""))
        out = self.status()
        self.assertEqual((out["result"], out["review"], out["to_fix"], out["unrecorded"]), ("INCOMPLETE", "stale", 0, []))
        self.assertIn(" 2/2 tasks done,", out["line"])
        self.assertIn(" 2/2 tests proven,", out["line"])

        text = self.brief("review")
        run = self.run.resolve().as_posix()
        for part in ("# Review the correction\n", f"Commit with the correction: {line['commit']}\n",
                     f"Notes of the agent that made it: {run}/logs/R1-notes.md\n",
                     "\n- high · price.py:2 · A price below ten turns negative. · net(5) returns -5\n",
                     f"{run}/review.previous.json", self.command("package"), self.command("status")):
            self.assertIn(part, text)
        for part in ("could not prove", "{{", "\n\n\n"):
            self.assertNotIn(part, text)
        self.package()
        out = self.review()
        self.assertEqual((out["result"], out["reasons"], out["to_fix"]), ("PASS", [], 0))
        self.assertIn(f"\n| 1 review point | R1 Fix review findings | the test fails | `{line['commit'][:7]}` | |\n", self.card())
        self.assertIn("2/2 tasks · suite pass · 2/2 criteria · 2/2 tests proven", self.card())
        self.assertEqual(self.review(FINDING)["to_fix"], 0)  # never a second round
        resumed = self.start(plan())[1]
        self.assertEqual((resumed["done"], resumed["tasks"]), (["T1", "T2"], []))

    def test_a_repeated_call_returns_the_recorded_pass(self):
        entry = self.corrected()
        for extra in ((), ("--blocked",)):
            code, out, again = self.fix(*extra)
            self.assertEqual((code, again["commit"], out["passed"]), (0, entry["commit"], ["R1"]), out)
        self.write("price.py", NET)
        code, out, _ = self.fix()
        self.assertEqual((code, "used" in out["error"]), (2, True), out)
        self.assertEqual(len(self.ledger()), 3)

    def test_a_later_commit_gets_a_full_review(self):
        self.corrected()
        self.write("other.txt", "x\n")
        build.git(self.repo, "add", "other.txt")
        build.git(self.repo, "commit", "-q", "-m", "by hand")
        self.assertIn("# Review the branch\n", self.brief("review"))

    def test_the_run_lines_of_all_touched_tasks_are_joined(self):
        self.ready()
        self.review(FINDING, {**FINDING, "file": "tax.py", "severity": "medium"})
        self.put({**CORRECTION, "tax.py": TAX_FIXED, "tests/test_tax.py": SEES_TAX})
        code, out, entry = self.fix()
        self.assertEqual(code, 0, out)
        self.assertEqual(entry["cmd"], f"{SUITE} -p test_price.py && {SUITE} -p test_tax.py")
        self.assertEqual((entry["proof"]["result"], len(self.committed())), ("proven", 4))
        self.status()
        self.assertIn("\n| 2 review points | R1 ", self.card())

    def test_each_run_line_starts_in_the_working_tree(self):
        text = plan()
        for name in ("price", "tax"):
            text = text.replace(f"tests/test_{name}.py", f"web/test_{name}.py").replace(f": {name}.py", f": web/{name}.py").replace(
                f"{SUITE} -p test_{name}.py", f"cd web && python -m unittest test_{name}")
        self.run.mkdir(parents=True)
        (self.run / "spec.md").write_text(SPEC, encoding="utf-8")
        self.assertEqual(self.start(text.replace(f"Suite: {SUITE}", "Suite: python -m unittest discover -s web"))[0], 0)
        move = lambda files: {"web/" + name.split("/")[-1]: data for name, data in files.items()}  # noqa: E731
        for tid, files in WORK.items():
            self.put(move(files))
            self.assertEqual(self.cli("gate", self.run, "--tasks", tid)[0], 0)
        self.package()
        self.review({**FINDING, "file": "web/price.py"})
        self.put(move({**CORRECTION, "tax.py": TAX_FIXED, "tests/test_tax.py": SEES_TAX}))
        code, out, entry = self.fix()
        self.assertEqual((code, entry["proof"]["result"], len(self.committed())), (0, "proven", 4), out)
        self.assertEqual((self.run / "logs/R1.log").read_text(encoding="utf-8").count("Ran 1 test in"), 2)

    def test_a_message_of_the_projects_own_form(self):
        self.ready()
        self.review(FINDING)
        self.put(CORRECTION)
        self.assertEqual(self.fix("--message", " ")[0], 2)
        self.assertEqual(self.fix("--blocked", "--message", "fix: x")[0], 2)
        code, out, _ = self.fix("--message", "fix: stop at zero")
        self.assertEqual((code, build.git(self.repo, "log", "-1", "--format=%s")), (0, "fix: stop at zero"), out)

    def test_a_correction_ends_with_the_trailer_and_the_run_passes(self):
        line = "Co-Authored-By: Bot <bot@example.invalid>"
        self.ready()
        code, out = self.start(plan(), "--trailer", line)
        self.assertEqual(code, 0, out)
        self.review(FINDING)
        self.put(CORRECTION)
        self.notes.write_text("solved: test_price\n", encoding="utf-8")
        code, out, entry = self.fix("--message", "fix: no negative price")
        self.assertEqual((code, out.get("passed")), (0, ["R1"]), out)
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%B"), f"fix: no negative price\n\n{line}")
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%(trailers)"), line)
        self.package()
        out = self.review()
        self.assertEqual((out["result"], out["unrecorded"], out["head"]), ("PASS", [], entry["commit"]), out["reasons"])

    def test_the_refusal_of_a_long_message_knows_that_no_trailer_can_be_added_now(self):
        line = "Co-Authored-By: Bot <bot@example.invalid>"
        self.ready()
        self.review(FINDING)
        self.put(CORRECTION)
        code, out, _ = self.fix("--message", f"fix: a\n\n{line}")
        self.assertEqual((code, len(self.ledger())), (2, 2), out)
        self.assertIn("start --trailer", out["error"])
        self.assertIn("start takes none while the correction has edits", out["error"])
        self.assertNotIn("run start again", out["error"])
        self.assertEqual(self.start(plan(), "--trailer", line)[0], 2)  # as the text says
        self.assertEqual(self.fix("--message", "fix: a")[1].get("passed"), ["R1"])  # and what it advises works

    def test_a_hook_that_formats_the_correction(self):
        self.ready()
        self.review(FINDING)
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\ngrep -q formatted price.py && exit 0\necho '# formatted' >> price.py\ngit add price.py\n",
                        encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        self.put(CORRECTION)
        code, out, entry = self.fix()
        self.assertEqual((code, self.state()), (0, (entry["commit"], "")), out)
        self.assertEqual(build.git(self.repo, "show", "HEAD:price.py"), NET_FIXED + "# formatted")

    def test_a_first_failure_leaves_everything_for_the_second_attempt(self):
        before, entry = self.failed_once()
        self.assertEqual((before["result"], before["to_fix"]), ("FAIL", 1))
        self.assertIn(VACUOUS, entry["reason"])
        self.assertEqual(("patch" in entry, "final" in entry, self.patch.exists()), (False, False, False))
        self.assertEqual([(e["task"], e["status"]) for e in self.ledger()[2:]], [("R1", "fail")])
        self.assertEqual(self.state(), (self.old, "M price.py"))
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NET_FIXED)
        out = self.status()
        self.assertEqual((out["to_fix"], out["patches"], out["review"]), (1, {}, "current"))
        self.assertEqual(out["reasons"], [*before["reasons"], "working tree is dirty"])
        self.assertIn("\n| 1 review point | R1 Fix review findings | the first attempt failed, a second one is open | | |\n", self.card())
        self.assertNotIn("the correction failed", self.card())

        text = self.brief("fix")
        for part in ("\n- high · price.py:2 · A price below ten turns negative. · net(5) returns -5\n",
                     "\n## This is the second and last attempt\n", f"\nThe first one failed: {entry['reason']}\n",
                     f"\nIts log is {self.run.resolve().as_posix()}/logs/R1.log. ", f"\n    {self.command('gate', '--fix')}\n"):
            self.assertIn(part, text)
        for part in ("{{", "\n\n\n", "-debug.md"):
            self.assertNotIn(part, text)
        self.assertEqual(self.state(), (self.old, "M price.py"))

        self.write("tests/test_price.py", SEES_PRICE)
        code, out, entry = self.fix()
        self.assertEqual((code, out["passed"], self.state()), (0, ["R1"], (entry["commit"], "")), out)
        self.assertEqual(self.committed(), ["price.py", "tests/test_price.py"])
        self.assertEqual([(e["task"], e["status"]) for e in self.ledger()[2:]], [("R1", "fail"), ("R1", "pass")])
        self.assertIn("# Review the correction\n", self.brief("review"))
        self.package()
        out = self.review()
        self.assertEqual((out["result"], out["reasons"], out["to_fix"]), ("PASS", [], 0))

    def test_the_first_brief_speaks_of_no_failure(self):
        self.ready()
        self.review(FINDING)
        text = self.brief("fix")
        self.assertIn("two attempts", text)
        self.assertNotIn("The first one failed", text)

    def test_a_second_failure_is_final(self):
        before, _ = self.failed_once()
        code, out, entry = self.fix()
        self.assertEqual((code, out["failed"], entry["patch"], entry["final"]), (1, ["R1"], str(self.patch), True), out)
        self.assertIn(VACUOUS, entry["reason"])
        self.assertIn(b"max(0, price - 10)", self.patch.read_bytes())
        self.assertEqual((self.state(), len(self.ledger())), ((self.old, ""), 4))
        out = self.status()
        reason = "the correction failed: " + entry["reason"]
        self.assertEqual((out["result"], out["review"], out["to_fix"]), (before["result"], "current", 0))
        self.assertEqual((before["result"], out["reasons"]), ("FAIL", [*before["reasons"], reason]))
        self.assertEqual(out["patches"], {"R1": str(self.patch)})
        self.assertIn("logs/R1-parked.patch", self.card().split("## Open points")[1])
        self.assertIn("\n| 1 review point | R1 Fix review findings | the correction failed | | |\n", self.card())
        self.assertIn("nothing to fix", self.brief("fix", 2))
        for dirty in (False, True):
            if dirty:
                self.write("price.py", NET_FIXED)
            code, out, _ = self.fix()
            self.assertEqual((code, "used" in out["error"]), (2, True), out)
        build.git(self.repo, "restore", "price.py")
        self.assertIn("# Review the branch\n", self.brief("review"))  # there is no correction to judge

    def test_a_failed_correction_keeps_a_verdict_that_was_pass(self):
        self.ready()
        self.assertEqual(self.review({**FINDING, "severity": "medium"})["result"], "PASS")
        self.write("price.py", "def net(price):\n    return 1\n")
        self.assertEqual((self.fix()[0], self.status()["result"]), (1, "INCOMPLETE"))
        self.assertEqual(self.fix()[0], 1)
        out = self.status()
        self.assertEqual((out["result"], out["reasons"]), ("PASS", ["the correction failed: exit 1"]))

    def test_a_hook_that_refuses_the_commit_fails_the_correction(self):
        self.ready()
        self.review(FINDING)
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho hook says no\nexit 1\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        self.put(CORRECTION)
        for parked in (False, True):
            code, _, entry = self.fix()
            self.assertEqual((code, entry["reason"]), (1, "git add or commit failed; see the log"))
            self.assertIn("hook says no", entry["tail"])
            self.assertEqual((self.state()[1] == "", self.patch.is_file()), (parked, parked))
        self.assertEqual(self.state()[0], self.old)

    def test_blocked_after_a_failure_ends_with_the_reason_of_that_attempt(self):
        _, first = self.failed_once()
        log = (self.run / "logs/R1.log").read_bytes()
        (self.run / "review.json").unlink()  # it ends at any point
        code, out, entry = self.fix("--blocked", "--reason", "the agent stopped")
        self.assertEqual((code, out["stray"], entry["patch"], entry["final"]), (1, [], str(self.patch), True), out)
        self.assertEqual((entry["reason"], entry["closed"]), (first["reason"], "implementer blocked: the agent stopped"))
        self.assertEqual([entry[key] for key in ("exit", "cmd", "points", "proof")], [first[key] for key in ("exit", "cmd", "points", "proof")])
        self.assertEqual(((self.run / "logs/R1.log").read_bytes(), self.state()), (log, (self.old, "")))
        out = self.review(FINDING)
        self.assertEqual((out["to_fix"], out["reasons"][-1]), (0, "the correction failed: " + first["reason"]))
        self.assertEqual(self.fix()[0], 2)

    def test_blocked_after_the_end_returns_the_record_and_changes_nothing(self):
        self.failed_once()
        self.fix()
        ledger = self.ledger()
        self.write("price.py", NET_FIXED)
        code, out, entry = self.fix("--blocked", "--reason", "too late")
        self.assertEqual((code, entry["reason"], "closed" in entry), (1, ledger[-1]["reason"], False), out)
        self.assertEqual(out["stray"], ["price.py"])  # after the end no edit belongs to the correction
        self.assertEqual((self.ledger(), self.state()), (ledger, (self.old, "M price.py")))

    def test_points_can_be_rejected_after_a_failed_attempt(self):
        self.failed_once()
        self.write("price.py", NET)
        self.assertIn("R1-notes.md", self.fix()[1]["error"])
        self.notes.write_text("rejected: net() never sees such a price\n", encoding="utf-8")
        code, out, entry = self.fix()
        self.assertEqual((code, entry["status"], self.status()["to_fix"]), (0, "rejected", 0), out)

    def test_a_refusal_costs_no_attempt(self):
        self.failed_once()
        self.write("helper.py", "x = 1\n")
        code, out, _ = self.fix()
        self.assertEqual((code, "helper.py" in out["error"], len(self.ledger())), (2, True, 3), out)
        (self.repo / "helper.py").unlink()
        self.write("tests/test_price.py", SEES_PRICE)
        self.assertEqual(self.fix()[0], 0)

    def test_one_failure_of_an_older_version_counts_as_the_first(self):
        self.ready()
        self.review(FINDING)
        old = {"task": "R1", "status": "fail", "result": "FAIL", "commit": None, "cmd": SUITE, "exit": 1, "seconds": 1,
               "reason": "exit 1", "head": self.old, "points": ["one"]}
        with (self.run / "ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(old) + "\n")
        self.assertEqual(self.status()["to_fix"], 1)
        self.put(CORRECTION)
        code, out, _ = self.fix()
        self.assertEqual((code, out["passed"]), (0, ["R1"]), out)

    def test_start_names_the_command_that_goes_on_with_a_correction(self):
        self.ready()
        self.write("price.py", NET_FIXED)
        self.assertIn("commit or stash", self.start(plan())[1]["error"])  # nothing to correct yet
        self.review(FINDING)
        for attempts in (0, 1):
            code, out = self.start(plan())
            self.assertEqual((code, len(self.ledger())), (2, 2 + attempts), out)
            self.assertIn("price.py", out["error"])
            self.assertTrue(out["error"].endswith(self.command("brief", "fix")), out)
            self.assertEqual(self.state(), (self.old, "M price.py"))
            if not attempts:
                self.fix()
        self.write("other.txt", "mine\n")
        self.assertIn("commit or stash", self.start(plan())[1]["error"])
        (self.repo / "other.txt").unlink()
        self.fix()
        self.write("price.py", NET_FIXED)  # the correction has ended
        self.assertIn("commit or stash", self.start(plan())[1]["error"])

    def test_a_failed_suite_is_the_run_without_the_correction(self):
        self.ready(before={"price.py": "def net(price):\n    return price\n",
                           "tests/test_total.py": case("Total", "price", "assertGreaterEqual(price.net(5), 0)")})
        self.assertEqual(self.review()["result"], "FAIL")
        self.write("price.py", NET_FIXED)
        code, out, entry = self.fix()
        self.assertEqual((code, entry["cmd"]), (0, SUITE), out)
        self.assertEqual((entry["proof"]["result"], entry["proof"]["reason"]),
                         ("proven", f"the suite failed at {self.old[:7]}"))
        self.assertEqual(self.committed(), ["price.py"])

    def test_a_wrong_sentence_needs_a_reason_and_the_next_reviewer(self):
        self.ready(extra=", README.md")
        self.review({**FINDING, "severity": "medium"})
        self.write("README.md", "Prices\n")
        self.assertEqual(self.fix("--exempt", " ")[0], 2)
        code, out, entry = self.fix("--exempt", "wording\n only")
        self.assertEqual((code, entry["proof"]), (0, {"result": "weak", "reason": "wording only"}), out)
        text = self.brief("review")
        self.assertIn("record that under proof as R1: wording only\n", text)
        self.assertEqual(self.package()["proof"]["weak"], {"R1": "wording only"})
        out = self.review()
        self.assertEqual(out["result"], "INCOMPLETE")
        self.assertIn("R1 (wording only)", " ".join(out["reasons"]))
        self.assertEqual(self.review(proof={"R1": {"met": False, "evidence": "the sentence is still wrong"}})["result"], "FAIL")
        out = self.review(proof={"R1": {"met": True, "evidence": "README.md:1"}})
        self.assertEqual((out["result"], out["proof"]["proven"]), ("PASS", ["T1", "T2"]))
        self.assertIn(" | not proven: wording only | `" + self.head[:7] + "` | README.md:1 |\n", self.card())
        self.write("more.txt", "x\n")
        build.git(self.repo, "add", "more.txt")
        build.git(self.repo, "commit", "-q", "-m", "by hand")
        self.assertIn("\n- R1 Fix review findings: wording only\n", self.brief("review"))

    def test_without_the_reason_a_wrong_sentence_proves_nothing(self):
        self.ready(extra=", README.md")
        self.review(FINDING)
        self.write("README.md", "Prices\n")
        code, _, entry = self.fix()
        self.assertEqual((code, VACUOUS in entry["reason"]), (1, True), entry)

    def test_a_better_test_alone_is_committed_for_the_reviewer_to_judge(self):
        self.ready()
        self.review(proof={"T2": {"met": False, "evidence": "no negative amount"}})
        self.write("tests/test_tax.py", TEST_TAX + "        self.assertEqual(tax.tax(-5), -1)\n")
        code, out, entry = self.fix()
        self.assertEqual((code, entry["proof"]), (0, {"result": "exempt", "reason": "only tests changed"}), out)
        self.assertIn("record that under proof as R1: only tests changed\n", self.brief("review"))
        self.package()
        self.assertEqual(self.review()["result"], "PASS")
        self.assertEqual(self.review(proof={"R1": {"met": False, "evidence": "still weak"}})["result"], "FAIL")

    def test_every_point_rejected_with_notes(self):
        self.ready()
        self.review(FINDING)
        code, out, _ = self.fix()
        self.assertEqual((code, "R1-notes.md" in out["error"]), (2, True), out)
        self.notes.write_text(" \n", encoding="utf-8")
        self.assertEqual(self.fix()[0], 2)
        self.notes.write_text("rejected: net() never sees such a price\n", encoding="utf-8")
        code, out, entry = self.fix()
        self.assertEqual((code, out["ok"], entry["status"], entry["commit"]), (0, True, "rejected", None), out)
        self.assertEqual(self.state(), (self.old, ""))
        out = self.status()
        self.assertEqual((out["to_fix"], out["result"], out["review"]), (0, "FAIL", "current"))
        self.assertIn("\n| 1 review point | R1 Fix review findings | no change, every point was rejected | | |\n", self.card())
        text = self.brief("review")
        self.assertIn("# Review the correction\n", text)
        self.assertIn("/logs/R1-notes.md\n", text)
        self.assertNotIn("Commit with the correction", text)
        code, out, again = self.fix("--blocked")  # the agent died after its gate
        self.assertEqual((code, again["status"], len(self.ledger())), (0, "rejected", 3), out)

    def test_what_the_gate_refuses(self):
        self.ready()
        self.put(CORRECTION)
        for fields in ({"head": "old"}, {"findings": "none"}):
            self.review(**fields)
            code, out, _ = self.fix()
            self.assertEqual((code, "review" in out["error"]), (2, True), out)
        (self.run / "review.json").unlink()
        self.assertEqual(self.fix()[0], 2)
        self.review(FINDING)
        self.write("notes.txt", "mine\n")
        code, out, _ = self.fix()
        self.assertEqual((code, "notes.txt" in out["error"]), (2, True), out)
        (self.repo / "notes.txt").unlink()
        for extra in (("--tasks", "T1"), ("--blocked", "T1"), ("--reason", "x"), ("--blocked", "--exempt", "x")):
            self.assertEqual(self.fix(*extra)[0], 2, extra)
        for args in (("--tasks", "T1", "--exempt", "x"), ("--tasks", "T1", "--blocked"), ("--blocked",)):
            self.assertEqual(self.cli("gate", self.run, *args)[0], 2, args)
        self.assertEqual(len(self.ledger()), 2)
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NET_FIXED)

    def test_an_agent_that_ended_early_is_recorded_and_cleared_away(self):
        self.ready()
        self.review(FINDING)
        self.put(CORRECTION)
        code, out, entry = self.fix("--blocked", "--reason", "the agent ended without a result")
        self.assertEqual((code, entry["reason"]), (1, "implementer blocked: the agent ended without a result"), out)
        self.assertEqual((self.state(), self.patch.is_file()), ((self.old, ""), True))
        code, out, again = self.fix("--blocked")  # the record answers, there is no second entry
        self.assertEqual((code, again["reason"], len(self.ledger())), (1, entry["reason"], 3), out)

    def test_an_interruption_while_the_edits_move_aside_stays_a_failure(self):
        import vafer_gate
        import vafer_proof as proof
        self.ready()
        self.review(FINDING)
        self.write("price.py", NET_FIXED)
        self.notes.write_text("solved\n", encoding="utf-8")
        self.assertEqual(self.fix()[0], 1)
        with mock.patch.object(vafer_gate, "park", side_effect=lambda *a: [proof.park(*a), sys.exit(9)]), \
                self.assertRaises(SystemExit):
            self.fix()
        self.assertEqual((self.state(), len(self.ledger())), ((self.old, ""), 3))
        code, out, entry = self.fix()  # nothing is changed now, and the notes do not make that a rejection
        self.assertEqual((code, entry["status"], entry["patch"]), (1, "fail", str(self.patch)), out)
        self.assertEqual((entry["final"], self.status()["to_fix"]), (True, 0))

    def test_a_long_suite_gets_the_time_that_package_has(self):
        import vafer_fix
        for extra, seconds in ((), 1800), (("--timeout", "7"), 7):
            with mock.patch.object(build.vb, "cmd_fix", return_value=(0, {})) as called:
                self.cli("gate", self.run, "--fix", *extra)
            self.assertEqual(called.call_args[0][1], seconds)
        self.assertIs(build.vb.cmd_fix, vafer_fix.cmd_fix)


class JoinedOutputTest(unittest.TestCase):
    def test_several_commands_share_one_log_and_one_time_limit(self):
        from vafer_verify import run_cmd
        say = "python -c \"print('{}'); raise SystemExit({})\""
        nap = 'python -c "import time; time.sleep(4)"'
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            self.assertEqual(run_cmd([say.format("one", 0), say.format("two", 4), say.format("three", 0)], tmp, log, 60)[0], 4)
            self.assertEqual(log.read_text(encoding="utf-8").splitlines()[1:], ["one", "two"])
            code, seconds = run_cmd([nap, nap], tmp, log, 6)
            self.assertEqual((code, seconds < 8), (None, True), seconds)

    def test_a_skipped_part_does_not_hide_the_tests_that_ran(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            for text, result in (("Ran 2 tests in 0.1s\n\nOK\nRan 5 tests in 0.1s\n\nOK (skipped=2)\n", "PASS"),
                                 ("Ran 2 tests in 0.1s\n\nOK (skipped=2)\nRan 1 test in 0.1s\n\nOK (skipped=1)\n", "INCOMPLETE")):
                log.write_text("$ a && b\n" + text, encoding="utf-8")
                self.assertEqual(build.vb.test_result(log, 0), result)


OPEN = {"verdict": "FAIL", "to_fix": 1}
START, ARGS, COMMAND = build.START, build.ARGS, build.COMMAND


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FixWorkflowTest(unittest.TestCase):
    play, labels = build.WorkflowTest.play, build.WorkflowTest.labels

    def tail(self, played):
        labels = self.labels(played)
        self.assertEqual(labels[:4], ["start", "impl:T1", "impl:T2", "impl:T3"])
        self.assertEqual(len({c["display"] for c in played["calls"]}), len(labels))
        return labels[4:]

    def test_no_agent_without_an_open_point_and_two_with_one(self):
        played = self.play(review={"to_fix": 0})
        self.assertEqual((self.tail(played), played["result"]["fix"]), (["review"], None))
        for count in (1, 3):
            played = self.play(review={**OPEN, "to_fix": count})
            self.assertEqual(self.tail(played), ["review", "correct", "recheck"])
            result = played["result"]
            self.assertEqual((result["ok"], result["result"], result["agents"]), (True, "PASS", 7))  # the last verdict counts
            self.assertEqual(result["fix"], {"gate": "pass", "reason": ""})
            self.assertEqual(result["rulings"][-1]["task"], "R1")

    def test_the_prompts_the_phase_and_the_labels(self):
        for lang, words in (("English", ["Fix the findings", "Review the correction"]),
                            ("Türkçe", ["Bulguları düzelt", "Düzeltmeyi incele"])):
            played = self.play(args={**ARGS, "language": lang}, review=OPEN)
            last = played["calls"][-2:]
            self.assertEqual([c["display"] for c in last], words)
            self.assertEqual([(c["phase"], c["effort"]) for c in last], [("Fix review findings", "high")] * 2)
        for call, role in zip(last, ("fix", "review")):
            self.assertIn(f'{COMMAND}brief "C:/r/run" {role}\n', call["prompt"])
            self.assertLess(len(call["prompt"].split()), 90)
        self.assertIn("title: 'Fix review findings'", build.WORKFLOW.read_text(encoding="utf-8"))

    def test_there_is_never_a_second_round(self):
        played = self.play(review=OPEN, recheck={"verdict": "FAIL", "to_fix": 2, "findings": 4})
        self.assertEqual(self.tail(played), ["review", "correct", "recheck"])
        result = played["result"]
        self.assertEqual((result["ok"], result["result"], result["review"]["findings"]), (False, "FAIL", 4))

    def test_a_failed_correction_is_closed_and_leaves_the_first_verdict(self):
        for verdict in ("FAIL", "PASS"):
            played = self.play(review={"verdict": verdict, "to_fix": 1}, gateFails={"R1": 1})
            self.assertEqual(self.tail(played), ["review", "correct", "record:R1"])
            call, result = played["calls"][-1], played["result"]
            self.assertRegex(call["prompt"], f'{re.escape(COMMAND)}gate "C:/r/run" --fix --blocked --reason "[^"]+"\n')
            self.assertEqual((call["effort"], call["phase"]), ("low", "Fix review findings"))
            self.assertEqual((result["result"], result["ok"]), (verdict, verdict == "PASS"))
            self.assertEqual(result["fix"], {"gate": "fail", "reason": "exit 1"})  # not that of the closing command

    def test_a_refused_correction_is_never_a_pass(self):
        for verdict in ("FAIL", "PASS"):
            played = self.play(review={"verdict": verdict, "to_fix": 1}, refused={"correct": "no task declares helper.py"})
            self.assertEqual(self.tail(played), ["review", "correct"])
            result = played["result"]
            self.assertEqual((result["ok"], result["result"]), (False, "INCOMPLETE"))
            self.assertEqual(result["fix"], {"gate": "refused", "reason": "no task declares helper.py"})

    def test_a_correction_that_could_not_be_closed_is_never_a_pass(self):
        first = {"verdict": "PASS", "to_fix": 1}
        for scenario, gate in (({"fail": ["record:R1"]}, "refused"), ({"recordError": "still running"}, "refused"),
                               ({"recordStray": ["src/greet.py"]}, "fail")):  # edits that did not move aside
            result = self.play(review=first, gateFails={"R1": 1}, **scenario)["result"]
            self.assertEqual((result["ok"], result["result"], result["fix"]["gate"]), (False, "INCOMPLETE", gate), scenario)

    def test_the_record_of_a_pass_wins_over_the_report_of_a_failure(self):
        played = self.play(review=OPEN, gateFails={"R1": 1}, recorded=["R1"])
        self.assertEqual(self.tail(played), ["review", "correct", "record:R1", "recheck"])
        self.assertEqual((played["result"]["ok"], played["result"]["fix"]), (True, {"gate": "pass", "reason": ""}))

    def test_an_agent_without_a_result_is_settled_by_the_script(self):
        for how in ("fail", "none"):
            played = self.play(review=OPEN, **{how: ["correct"]})
            self.assertEqual(self.tail(played), ["review", "correct", "record:R1"])
            call = played["calls"][-1]
            self.assertIn(f'{COMMAND}gate "C:/r/run" --fix --blocked {build.SILENT}\n', call["prompt"])
            self.assertEqual((call["effort"], call["phase"]), ("low", "Fix review findings"))
            self.assertEqual((played["result"]["result"], played["result"]["fix"]["gate"]), ("FAIL", "fail"))
            played = self.play(review=OPEN, recorded=["R1"], **{how: ["correct"]})
            self.assertEqual(self.tail(played), ["review", "correct", "record:R1", "recheck"])
            self.assertTrue(played["result"]["ok"])
        played = self.play(review=OPEN, fail=["correct", "record:R1"])
        self.assertEqual((played["result"]["fix"]["gate"], played["result"]["result"]), ("refused", "INCOMPLETE"))

    def test_a_correction_nobody_judged_is_not_a_pass(self):
        for scenario in ({"fail": ["recheck"]}, {"recheck": {"package_error": "missing"}}, {"recheck": {"suite_exit": 1}}):
            played = self.play(review=OPEN, **scenario)
            self.assertEqual(self.tail(played), ["review", "correct", "recheck"])
            self.assertFalse(played["result"]["ok"], scenario)

    def test_limits_a_switched_off_review_and_unfinished_tasks_skip_it(self):
        for scenario in ({"args": {**ARGS, "limits": {"tasks": 2}}}, {"args": {**ARGS, "review": False}},
                         {"gateFails": {"T1": 2}}, {"fail": ["review"]}, {"review": {**OPEN, "package_error": "missing"}}):
            played = self.play(**{"review": OPEN, **scenario})
            self.assertNotIn("correct", self.labels(played), scenario)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FixIntegrationTest(FixCase):
    def play_round(self, corrections):
        self.run.mkdir(parents=True)
        (self.run / "spec.md").write_text(SPEC, encoding="utf-8")
        (self.run / "plan.md").write_text(plan(), encoding="utf-8")
        args = {k: p.as_posix() for k, p in {"plan": self.run / "plan.md", "repo": self.repo, "run": self.run,
                                             "script": build.SCRIPT}.items()}
        scenario = {"args": args, "python": sys.executable, "edits": {**WORK, "R1": corrections}, "evidence": CRITERIA,
                    "findings": [FINDING]}
        out = subprocess.run(["node", str(build.HARNESS), str(build.WORKFLOW), json.dumps(scenario)], cwd=self.repo,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        played = json.loads(out.stdout)
        return played, {c["label"]: c for c in played["calls"]}

    def test_a_whole_round_with_the_real_script(self):
        played, calls = self.play_round([{"price.py": NET_FIXED}, CORRECTION])  # one agent makes both attempts
        self.assertEqual(list(calls), ["start", "impl:T1", "impl:T2", "review", "correct", "recheck"], played["logs"])
        self.assertEqual((played["result"]["result"], played["result"]["fix"]["gate"]), ("PASS", "pass"), played)
        self.assertIn("A price below ten turns negative.", calls["correct"]["brief"])
        self.assertIn("# Review the branch\n", calls["review"]["brief"])
        self.assertIn("# Review the correction\n", calls["recheck"]["brief"])
        self.assertEqual([(e["task"], e["status"]) for e in self.ledger()], 
                         [("T1", "pass"), ("T2", "pass"), ("R1", "fail"), ("R1", "pass")])
        first = json.loads((self.run / "review.previous.json").read_text(encoding="utf-8"))
        self.assertEqual(first["findings"], [FINDING])
        out = self.status()
        self.assertEqual((out["result"], out["to_fix"], out["done"]), ("PASS", 0, ["T1", "T2"]))
        self.assertTrue(re.search(r"^\| 1 review point \| R1 Fix review findings \| the test fails ", self.card(), re.M))
        self.assertEqual(self.state()[1], "")

    def test_an_agent_that_stops_after_its_first_attempt_leaves_a_clean_tree(self):
        played, calls = self.play_round([{"price.py": NET_FIXED}])
        self.assertEqual(list(calls), ["start", "impl:T1", "impl:T2", "review", "correct", "record:R1"], played["logs"])
        result, entries = played["result"], self.ledger()[2:]
        self.assertEqual((result["result"], result["ok"], result["fix"]["gate"]), ("FAIL", False, "fail"))
        self.assertIn(VACUOUS, result["fix"]["reason"])
        self.assertEqual([(e["status"], e["reason"]) for e in entries], [("fail", result["fix"]["reason"])] * 2)
        self.assertEqual([e.get("final", False) for e in entries], [False, True])
        self.assertEqual((self.state()[1], (self.run / "logs/R1-parked.patch").is_file()), ("", True))


class TextTest(unittest.TestCase):
    def test_every_text_gives_the_correction_two_attempts(self):
        root = build.SCRIPT.parents[3]
        for name in ("skills/build/SKILL.md", "skills/build/briefs/fix.md", ".agents/skills/build/SKILL.md", "CHANGELOG.md", "README.md"):
            lines = (root / name).read_text(encoding="utf-8").splitlines()
            self.assertTrue([x for x in lines if "two attempts" in x], name)
            self.assertEqual([x for x in lines if re.search(r"You correct them once|fix. yourself, once|the one correction", x)], [], name)


if __name__ == "__main__":
    unittest.main()
