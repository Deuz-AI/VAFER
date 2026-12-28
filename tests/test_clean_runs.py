"""A run that executed no test is no pass, a check needs no folder, and what a test run leaves behind stays out of the way."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_brief as briefs
import test_build as build
import vafer_proof as proof
import vafer_verify as verify

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
ROOT = build.REPOSITORY
VERIFY = ROOT / "skills/verify/scripts/vafer_verify.py"

JEST_NONE = "Test Suites: 1 skipped, 0 of 1 total\nTests:       1 skipped, 1 total\nSnapshots:   0 total\n"
JEST_ONE = "Test Suites: 1 passed, 1 total\nTests:       1 passed, 1 total\nSnapshots:   0 total\n"
VITEST_NONE = "\n Test Files  1 skipped (1)\n      Tests  1 skipped (1)\n   Start at  13:00:00\n"
VITEST_ONE = "\n Test Files  1 passed (1)\n      Tests  1 passed (1)\n   Start at  13:00:04\n"


def node(tests, passed, skipped=0, sign="ℹ"):
    return "".join(f"{sign} {what} {n}\n" for what, n in (("tests", tests), ("suites", 0), ("pass", passed), ("fail", 0),
                                                         ("cancelled", 0), ("skipped", skipped), ("todo", 0)))


CTEST = "    Start 1: a\n1/1 Test #1: a ....{}   0.01 sec\n\n100% tests passed, 0 tests failed out of {}\n"
DOTNET = "{}!  - Failed:     0, Passed:     {}, Skipped:     {}, Total:     {}, Duration: 3 ms - App.dll (net9.0)\n"
GO_NONE, GO_NO_FILE, GO_RAN = ("ok  \texample\t0.002s [no tests to run]\n", "?   \texample\t[no test files]\n", "ok  \texample\t0.4s\n")
PLAYWRIGHT = "\nRunning {} using {}\n\n{}"
PLAYED = PLAYWRIGHT.format("5 tests", "3 workers", "  5 passed (3.2s)\n")
CLEAR = "\x1b[1A\x1b[2K"  # the line reporter of Playwright goes up a line and clears it before it prints
LINE_REPORTER = "\nRunning 3 tests using 1 worker\n\n" + "".join(
    f"{CLEAR}[{n}/3] a.spec.ts:{line}:1 > {title}\n" for n, line, title in ((1, 3, "a"), (2, 4, "b"), (3, 5, "c"))) + CLEAR
BUN = "bun test v1.2.0\n\n{}Ran {} tests across 1 files. [12.00ms]\n"
OUTPUTS = {  # name: (output, exit code, result)
    "playwright, line reporter, all skipped": (LINE_REPORTER + "  3 skipped\n", 0, "INCOMPLETE"),
    "playwright, line reporter, all passed": (LINE_REPORTER + "  3 passed (1.2s)\n", 0, "PASS"),
    "playwright, line reporter, one skipped": (LINE_REPORTER + "  1 skipped\n  2 passed (1.2s)\n", 0, "PASS"),
    "playwright, line reporter, one failed": (
        LINE_REPORTER + "  1 failed\n    a.spec.ts:3:1 > a\n  2 passed (1.2s)\n", 1, "FAIL"),
    "jest, filter without a match": (JEST_NONE, 0, "INCOMPLETE"),
    "jest, no file": ("No tests found, exiting with code 0\n", 0, "INCOMPLETE"),
    "jest, one test": (JEST_ONE, 0, "PASS"),
    "jest, some ran": ("Tests:       2 skipped, 1 todo, 3 passed, 6 total\n", 0, "PASS"),
    "jest, one failed": ("Tests:       1 failed, 1 passed, 2 total\n", 1, "FAIL"),
    "jest, no file and an error": ("No tests found, exiting with code 1\n", 1, "FAIL"),
    "vitest, filter without a match": (VITEST_NONE, 0, "INCOMPLETE"),
    "vitest, no file": ("No test files found, exiting with code 0\n\nfilter: nofile\n", 0, "INCOMPLETE"),
    "vitest, one test": (VITEST_ONE, 0, "PASS"),
    "vitest, some ran": ("      Tests  2 passed | 1 skipped (3)\n", 0, "PASS"),
    "vitest in colour": ("\x1b[2m      Tests \x1b[22m \x1b[33m1 skipped\x1b[39m\x1b[90m (1)\x1b[39m\n", 0, "INCOMPLETE"),
    "node, no file": (node(0, 0), 0, "INCOMPLETE"),
    "node, no file, older": (node(0, 0, sign="#"), 0, "INCOMPLETE"),
    "node, one test": (node(1, 1), 0, "PASS"),
    "node, one test, older": (node(1, 1, sign="#"), 0, "PASS"),
    "node, all skipped": (node(1, 0, 1), 0, "INCOMPLETE"),
    "pytest, all skipped": ("1 skipped in 0.02s\n", 0, "INCOMPLETE"),
    "pytest, all skipped, framed": ("============ 1 skipped in 0.02s ============\n", 0, "INCOMPLETE"),
    "pytest, some ran": ("2 passed, 1 skipped in 0.02s\n", 0, "PASS"),
    "pytest, some ran, framed": ("====== 2 passed, 1 skipped, 3 warnings in 62.02s (0:01:02) ======\n", 0, "PASS"),
    "pytest, an expected failure ran": ("1 skipped, 1 xfailed in 0.02s\n", 0, "PASS"),
    "pytest, nothing found": ("no tests ran in 0.01s\n", 5, "INCOMPLETE"),
    "pytest, all deselected": ("1 deselected in 0.08s\n", 5, "INCOMPLETE"),
    "pytest, only listed": ("3 tests collected in 0.01s\n", 0, "INCOMPLETE"),
    "pytest, one failed": ("1 failed, 1 passed in 0.08s\n", 1, "FAIL"),
    "mocha, no match": ("\n\n  0 passing (1ms)\n\n", 0, "INCOMPLETE"),
    "mocha, only pending": ("\n  0 passing (1ms)\n  2 pending\n", 0, "INCOMPLETE"),
    "mocha, ran": ("\n  5 passing (12ms)\n  1 pending\n", 0, "PASS"),
    "go, no match": (GO_NONE, 0, "INCOMPLETE"),
    "go, no file": (GO_NO_FILE, 0, "INCOMPLETE"),
    "go, ran": (GO_RAN, 0, "PASS"),
    "go, ran before": ("ok  \texample\t(cached)\n", 0, "PASS"),
    "dotnet, no match": ("No test matches the given testcase filter `Name=x` in C:\\a\\App.dll\n", 0, "INCOMPLETE"),
    "dotnet, no test": ("No test is available in C:\\a\\App.dll. Make sure that the discoverer is registered.\n", 0, "INCOMPLETE"),
    "dotnet, ran": (DOTNET.format("Passed", 5, 0, 5), 0, "PASS"),
    "dotnet, all skipped": (DOTNET.format("Skipped", 0, 1, 1), 0, "INCOMPLETE"),
    "dotnet, ran, detailed": ("Total tests: 5\n     Passed:     5\n Total time: 1.2 Seconds\n", 0, "PASS"),
    "dotnet, all skipped, detailed": ("Total tests: 1\n    Skipped: 1\n Total time: 1.2 Seconds\n", 0, "INCOMPLETE"),
    "maven, nothing": ("[INFO] No tests to run.\n", 0, "INCOMPLETE"),
    "maven, switched off": ("[INFO] Tests are skipped.\n", 0, "INCOMPLETE"),
    "maven, ran": ("Tests run: 5, Failures: 0\n", 0, "PASS"),
    "maven, all skipped": ("[WARNING] Tests run: 2, Failures: 0, Errors: 0, Skipped: 2\n", 0, "INCOMPLETE"),
    "rspec, nothing": ("No examples found.\n\n0 examples, 0 failures\n", 0, "INCOMPLETE"),
    "rspec, all pending": ("2 examples, 0 failures, 2 pending\n", 0, "INCOMPLETE"),
    "rspec, ran": ("2 examples, 0 failures, 1 pending\n", 0, "PASS"),
    "phpunit, nothing": ("No tests executed!\n", 0, "INCOMPLETE"),
    "phpunit, all skipped": ("OK, but some tests were skipped!\nTests: 1, Assertions: 0, Skipped: 1.\n", 0, "INCOMPLETE"),
    "phpunit, ran": ("OK (5 tests, 10 assertions)\n", 0, "PASS"),
    "deno, nothing": ("ok | 0 passed | 0 failed (3ms)\n", 0, "INCOMPLETE"),
    "deno, ran": ("ok | 3 passed (2 steps) | 0 failed (3ms)\n", 0, "PASS"),
    "ctest, nothing": ("No tests were found!!!\n", 0, "INCOMPLETE"),
    "ctest, ran": (CTEST.format("   Passed", 1), 0, "PASS"),
    "ctest, all skipped": (CTEST.format("***Skipped", 1), 0, "INCOMPLETE"),
    "ctest, all disabled": (CTEST.format("***Not Run (Disabled)", 0), 0, "INCOMPLETE"),
    "unittest, nothing": ("\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n", 5, "INCOMPLETE"),
    "unittest, a skipped class": ("\nRan 0 tests in 0.000s\n\nOK (skipped=1)\n", 0, "INCOMPLETE"),
    "unittest, all skipped": ("\nRan 2 tests in 0.001s\n\nOK (skipped=2)\n", 0, "INCOMPLETE"),
    "unittest, two parts of one test skipped": ("\nRan 1 test in 0.001s\n\nOK (skipped=2)\n", 0, "PASS"),
    "unittest, an expected failure ran": ("\nRan 2 tests in 0.001s\n\nOK (skipped=1, expected failures=1)\n", 0, "PASS"),
    "playwright, ran": (PLAYED, 0, "PASS"),
    "playwright, a flaky one": (PLAYWRIGHT.format("5 tests", "3 workers", "  1 flaky\n    [chromium] > a.spec.ts:3:1 > a\n"
                                                  "  4 passed (3.2s)\n"), 0, "PASS"),
    "playwright, only a flaky one": (PLAYWRIGHT.format("1 test", "1 worker", "  1 flaky\n"), 0, "PASS"),
    "playwright, some skipped": (PLAYWRIGHT.format("5 tests", "3 workers", "  2 skipped\n  3 passed (1.5m)\n"), 0, "PASS"),
    "playwright, all skipped": (PLAYWRIGHT.format("3 tests", "1 worker", "  3 skipped\n"), 0, "INCOMPLETE"),
    "playwright, all skipped, a shard": (PLAYWRIGHT.format("3 tests", "1 worker, shard 1 of 2", "  3 skipped\n"), 0, "INCOMPLETE"),
    "playwright, one failed": (PLAYWRIGHT.format("5 tests", "3 workers", "  1 failed\n    a.spec.ts:3:1\n  4 passed (3.2s)\n"), 1, "FAIL"),
    "playwright after an empty vitest": ("No test files found, exiting with code 0\n" + PLAYED, 0, "PASS"),
    "playwright, all skipped after an empty vitest": ("No test files found, exiting with code 0\n" + PLAYWRIGHT.format(
        "3 tests", "1 worker", "  3 skipped\n"), 0, "INCOMPLETE"),
    "playwright, two runs, one without a test": (PLAYWRIGHT.format("3 tests", "1 worker", "  3 skipped\n") + PLAYED, 0, "PASS"),
    "playwright, a quoted summary beside skipped tests": (PLAYWRIGHT.format(
        "3 tests", "1 worker", "the page says 5 passed (3.2s) today\n  3 skipped\n"), 0, "INCOMPLETE"),
    "playwright, no summary": (PLAYWRIGHT.format("3 tests", "1 worker", "done\n"), 0, "PASS"),
    "a line of skipped tests without playwright": ("  3 skipped\n", 0, "PASS"),
    "a quoted summary of playwright beside an empty run": ("the log says 5 passed (3.2s) here\n" + JEST_NONE, 0, "INCOMPLETE"),
    "bun, ran": (BUN.format(" 5 pass\n 0 fail\n", 5), 0, "PASS"),
    "bun, some skipped": (BUN.format(" 1 pass\n 2 skip\n 0 fail\n 1 expect() calls\n", 3), 0, "PASS"),
    "bun, all skipped": (BUN.format(" 0 pass\n 3 skip\n 0 fail\n", 3), 0, "INCOMPLETE"),
    "bun, nothing": (BUN.format("", 0), 0, "INCOMPLETE"),
    "bun, one failed": (BUN.format(" 1 pass\n 1 fail\n", 2), 1, "FAIL"),
    "bun, all skipped beside a full pytest": (BUN.format(" 0 pass\n 3 skip\n 0 fail\n", 3) + "2 passed in 0.02s\n", 0, "PASS"),
    "an empty package beside a full one, go": (GO_NO_FILE + GO_RAN + GO_NONE, 0, "PASS"),
    "an empty package beside a full one, jest": (JEST_ONE + "No tests found, exiting with code 0\n", 0, "PASS"),
    "an empty package beside a full one, dotnet": ("No test is available in B.dll.\n" + DOTNET.format("Passed", 5, 0, 5), 0, "PASS"),
    "two runners, one without a test": (VITEST_NONE + "2 passed in 0.02s\n", 0, "PASS"),
    "two runners without a test": (VITEST_NONE + node(0, 0) + GO_NO_FILE, 0, "INCOMPLETE"),
    "a quoted text": ("checked that it prints 'No tests found, exiting with code 0' and 0 passing (1ms)\n"
                      "saw 1 skipped in 0.02s and the line Tests run: 0, Failures: 0 today\n", 0, "PASS"),
    "a quoted text beside an empty run": ("the example says 2 passed in 0.02s\n" + JEST_NONE, 0, "INCOMPLETE"),
    "no known summary": ("12 tests passed in 0.3s\nTests: 5 fine, 0 broken\n4 warnings in 0.2s\nFailed: 0\n", 0, "PASS"),
    "no output": ("", 0, "PASS"),
    "no known summary, exit 5": ("bad\n", 5, "FAIL"),
}


class RunsWithoutATest(unittest.TestCase):
    def test_every_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            for name, (output, code, result) in OUTPUTS.items():
                for end in ("\n", "\r\n"):
                    with self.subTest(name, end=end):
                        log.write_bytes(("$ the command\n" + output.replace("\n", end)).encode("utf-8"))
                        self.assertEqual(verify.test_result(log, code), result)

    def test_a_reason_without_control_sequences(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "x.log"
            log.write_bytes(f"$ the command\n{CLEAR}\x1b[31mError: expect(received).toBe(expected)\x1b[39m\n".encode("utf-8"))
            self.assertEqual(proof.verdict(log, 1, 0.5), {"result": "proven", "exit": 1, "seconds": 0.5,
                                                          "reason": "Error: expect(received).toBe(expected)"})

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_real_run_of_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            for text, result in (("test('a', { skip: true }, () => {})", "INCOMPLETE"), ("test('a', () => {})", "PASS")):
                (Path(tmp) / "a.test.mjs").write_text(f"import test from 'node:test'\n{text}\n", encoding="utf-8")
                log = Path(tmp) / "x.log"
                code = verify.run_cmd("node --test a.test.mjs", tmp, log, 60)[0]
                self.assertEqual((code, verify.test_result(log, code)), (0, result), log.read_text(encoding="utf-8"))


PRINTS = "python -c \"import unittest; [print('line', n) for n in range({})]; {}\""


class CheckWithoutAFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer bü "))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo, self.temp = self.tmp / "project ş", self.tmp / "temp"
        for folder in (self.repo / "tests", self.temp):
            folder.mkdir(parents=True)
        (self.repo / "tests/test_it.py").write_text(
            "import unittest\nclass Test(unittest.TestCase):\n    def test_it(self): self.assertEqual(3, 3)\n", encoding="utf-8")

    def listing(self):
        return {p.relative_to(self.repo).as_posix(): p.read_bytes() if p.is_file() else None for p in self.repo.rglob("*")}

    def check(self, command, *extra):
        env = {**os.environ, **dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(self.temp))}
        proc = subprocess.run([sys.executable, str(VERIFY), str(self.repo), *extra, *(["--command", command] if command else [])],
                              capture_output=True, env=env)
        self.assertEqual(proc.stderr.decode("utf-8", "replace"), "")
        return proc.returncode, json.loads(proc.stdout)

    def test_the_same_verdict_without_a_trace(self):
        before = self.listing()
        nap = 'python -c "import time; print(1, flush=True); time.sleep(60)"'
        cases = (("python -m unittest discover -s tests", (), "PASS", 0, []),
                 (PRINTS.format(40, "raise SystemExit(3)"), (), "FAIL", 1, ["test command exited 3"]),
                 ("python -m unittest discover -s tests -p missing.py", (), "INCOMPLETE", 1, ["no tests executed"]),
                 (nap, ("--timeout", "2"), "FAIL", 1, ["timeout"]))
        for n, (command, extra, result, code, reasons) in enumerate(cases):
            with self.subTest(command):
                got, out = self.check(command, *extra)
                self.assertEqual((got, out.get("result"), out.get("reasons")), (code, result, reasons), out)
                self.assertEqual((self.listing(), list(self.temp.iterdir())), (before, []))
                self.assertNotIn("log", out)
                folder = self.repo / f".vafer/build/check-{n}/targeted"
                kept_code, kept = self.check(command, str(folder), *extra)
                self.assertTrue(Path(kept.pop("log")).is_file())
                tail = out.pop("tail")
                self.assertEqual({**out, "seconds": 0}, {**kept, "seconds": 0})
                self.assertEqual(kept_code, code)
                shutil.rmtree(self.repo / ".vafer")
                if n == 1:
                    self.assertEqual(tail, "\n".join(f"line {k}" for k in range(10, 40)))
                if result == "PASS":
                    self.assertIn("Ran 1 test in ", tail)
                if extra:
                    self.assertEqual(tail, "1")

    def test_without_a_command(self):
        before = self.listing()
        code, out = self.check("", "--scope", "full")
        self.assertEqual((code, out), (1, {"scope": "full", "cmd": "", "repo": str(self.repo.resolve()), "ok": False,
                                           "reasons": ["no applicable test command found"], "result": "INCOMPLETE"}))
        self.assertEqual((self.listing(), list(self.temp.iterdir())), (before, []))

    def test_the_texts_show_the_form_without_a_folder(self):
        skill = (ROOT / "skills/verify/SKILL.md").read_text(encoding="utf-8")
        self.assertIn('/scripts/vafer_verify.py" . --scope targeted --command "', skill)
        self.assertRegex(skill, r"`\.vafer/build/<date>-<name>-verify/targeted` after the dot")
        self.assertIn("When the user names a command, run exactly that one", skill)
        self.assertIn("vafer_verify.py . --scope targeted --command", (ROOT / ".agents/skills/verify/SKILL.md").read_text(encoding="utf-8"))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for form in ("vafer_verify.py . --command ", "vafer_verify.py . .vafer/build/example-verify/targeted --command "):
            self.assertIn("\npython skills/verify/scripts/" + form, readme)


OLD, NEW = "def net(p):\n    return p\n", "def net(p):\n    return p - 10\n"
TEST = '''import os
import unittest
from price import net


def leave(name, data):
    os.makedirs(os.path.dirname(name) or ".", exist_ok=True)
    with open(name, "wb") as file:
        file.write(data)


class Price(unittest.TestCase):
    def test_net(self):
        leave("coverage/report.txt", b"net %d\\n" % net(50))
        if net(50) != 40:
            leave("shots/deep/fail.png", b"\\x89PNG %d" % net(50))
        self.assertEqual(net(50), 40)
'''
QUIET = TEST.replace('        leave("coverage', '        0 and leave("coverage')
FIXED, SEES = NEW.replace("return p", "return 0 if p < 10 else p"), TEST + "        self.assertEqual(net(5), 0)\n"
RUN = "python -m unittest discover -s tests -p test_price.py"
PLAN = build.plan(build.block("T1", "Take ten off", files="price.py, tests/test_price.py", run=RUN, proof=None), build.block("T2"),
                  header="Goal: Prices\nSuite: python -m unittest discover -s tests")


class LeftCase(briefs.BriefCase):
    def begin_price(self, test=TEST, text=PLAN, **more):
        """HEAD holds price.py; the task changes it and adds a test."""
        for name, content in {"price.py": OLD, ".gitignore": "*.tmp\n", **more}.items():
            self.write(name, content)
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        code, out = self.start(text)
        self.assertEqual(code, 0, out)
        self.head = build.git(self.repo, "rev-parse", "HEAD")
        self.write("price.py", NEW)
        self.write("tests/test_price.py", test)

    def lying(self, tid):
        """What the run folder holds under logs/<id>-left."""
        folder = self.run / f"logs/{tid}-left"
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}

    def assert_gone(self, *names):
        self.assertEqual([name for name in names if (self.repo / name).exists()], [])

    def passes(self, code, out, left, tid="T1"):
        self.assertEqual((code, out.get("passed"), out.get("left")), (0, [tid], left), out)
        self.assertEqual((out["stray"], self.dirty()), ([], ""))
        self.assertNotIn("left", out["results"][0])

    def refuses(self, name, code, out):
        self.assertEqual((code, name in out.get("error", "")), (2, True), out)
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertFalse((self.run / "ledger.jsonl").exists())


class LeftBehind(LeftCase):
    def test_a_finished_run_names_them_and_passes(self):
        self.begin_price()
        self.passes(*self.gate(), ["coverage/report.txt", "shots/deep/fail.png"])
        self.assertEqual(self.committed(), ["price.py", "tests/test_price.py"])
        self.assertEqual(self.lying("T1"), {"coverage/report.txt": b"net 40\n", "coverage/report.txt.2": b"net 50\n",
                                            "shots/deep/fail.png": b"\x89PNG 50"})
        self.assert_gone("coverage", "shots")
        self.assertEqual(self.gate()[1].get("left"), ["coverage/report.txt", "shots/deep/fail.png"])  # the recorded answer
        self.build_one("T2", "src/t2.py")
        text = self.brief("review")
        self.assertIn("belongs in the branch", text)
        self.assertIn("\n- T1 Take ten off: coverage/report.txt, shots/deep/fail.png\n", text)

        suite = self.cli("package", self.run)[1]
        self.assertEqual((suite["suite"]["result"], suite["suite"]["uncommitted"], suite["suite"].get("left")),
                         ("PASS", [], ["coverage/report.txt"]))
        self.assertEqual((self.lying("suite"), self.dirty()), ({"coverage/report.txt": b"net 40\n"}, ""))
        self.assert_gone("coverage")
        review = {"head": suite["head"], "findings": [], "declined": []}
        (self.run / "review.json").write_text(json.dumps(review), encoding="utf-8")
        code, out = self.cli("status", self.run)
        self.assertEqual((code, out["result"]), (0, "PASS"), out)
        self.assertEqual(out.get("left"), {"T1": ["coverage/report.txt", "shots/deep/fail.png"], "suite": ["coverage/report.txt"]})
        card = (self.run / "card.md").read_text(encoding="utf-8")
        self.assertIn("- T1 Take ten off · its test runs left files that no task declares, now in logs/T1-left: "
                      "coverage/report.txt, shots/deep/fail.png\n", card)
        self.assertIn("- suite · its run left files that no task declares, now in logs/suite-left: coverage/report.txt\n", card)

        (self.repo / "price.py").write_text(FIXED, encoding="utf-8")  # the correction leaves files behind as well
        self.write("tests/test_price.py", SEES)
        finding = {"file": "price.py", "line": 2, "severity": "high", "claim": "Below ten.", "evidence": "net(5) is -5"}
        (self.run / "review.json").write_text(json.dumps({**review, "findings": [finding]}), encoding="utf-8")
        self.passes(*self.cli("gate", self.run, "--fix"), ["coverage/report.txt"], "R1")
        self.assertEqual(self.lying("R1"), {"coverage/report.txt": b"net 40\n"})
        self.assertIn("/logs/R1-left. Decide whether one belongs in the branch: coverage/report.txt\n", self.brief("review"))
        self.assertEqual(self.cli("status", self.run)[1]["left"]["R1"], ["coverage/report.txt"])
        self.assertIn("- R1 Fix review findings · its test runs left files", (self.run / "card.md").read_text(encoding="utf-8"))

    def test_a_failed_attempt_leaves_a_clean_tree_for_the_next(self):
        self.begin_price()
        self.write("price.py", OLD + "# not yet\n")
        code, out = self.gate()
        self.assertEqual((code, out["failed"], out.get("left"), out["stray"]),
                         (1, ["T1"], ["coverage/report.txt", "shots/deep/fail.png"], []))
        self.brief(tid="T1")  # it refuses while a file of nobody is in the tree
        self.write("price.py", NEW)
        self.write("tests/test_price.py", QUIET)
        self.passes(*self.gate(), ["shots/deep/fail.png"])
        self.assertEqual(self.cli("status", self.run)[1]["left"], {"T1": ["coverage/report.txt", "shots/deep/fail.png"]})

    def test_only_the_first_five_are_named(self):
        self.begin_price(TEST.replace("        if net", "        [leave(f'out/{n}.txt', b'') for n in range(7)]\n        if net"))
        self.passes(*self.gate(), ["coverage/report.txt", "out/0.txt", "out/1.txt", "out/2.txt", "out/3.txt", "and 4 more"])
        self.assertEqual(len(self.lying("T1")), 10)  # the report has two versions
        self.assertEqual(len(self.ledger()[0]["left"]), 9)

    def test_a_file_that_was_there_before_stops_the_gate(self):
        self.begin_price()
        self.write("coverage/report.txt", "mine\n")
        self.refuses("coverage/report.txt", *self.gate())
        self.assertEqual((self.repo / "coverage/report.txt").read_bytes().split(), [b"mine"])
        self.assertFalse((self.run / "logs/T1-left").exists())

    def test_the_suite_leaves_what_was_there_before(self):
        self.begin_price()
        self.gate()
        self.write("coverage/report.txt", "mine\n")
        self.write("notes.txt", "mine\n")
        suite = self.cli("package", self.run)[1]["suite"]
        self.assertEqual((suite["uncommitted"], suite.get("left")), (["coverage/report.txt", "notes.txt"], []))
        self.assertFalse((self.run / "logs/suite-left").exists())

    def test_a_tracked_file_an_ignored_one_and_one_of_another_task(self):
        ignored = QUIET.replace("        if net", "        leave('gen/cache.tmp', b'x')\n        if net")
        self.begin_price(ignored)
        self.passes(*self.gate(), ["shots/deep/fail.png"])
        self.assertEqual((self.repo / "gen/cache.tmp").read_bytes(), b"x")
        for name, only in (("README.md", "True"), ("README.md", "net(50) == 50"), ("src/t2.py", "True")):
            with self.subTest(name, only=only):
                self.tearDown()
                self.setUp()
                self.begin_price(QUIET.replace("        if net", f"        if {only}: leave({name!r}, b'x')\n        if net"))
                self.refuses(name, *self.gate())
                self.assertEqual((self.repo / name).read_bytes(), b"x")
                self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)

    def test_a_copy_of_another_kind_stays(self):
        self.begin_price()
        for name in ("coverage", "shots/deep/fail.png/old.txt"):
            self.write((self.run / "logs/T1-left" / name).relative_to(self.repo), "older")
        (self.run / "logs/T1-left/coverage").chmod(0o444)
        self.passes(*self.gate(), ["coverage/report.txt", "shots/deep/fail.png"])
        self.assertEqual(self.lying("T1"), {
            "coverage": b"older", "coverage.2/report.txt": b"net 40\n", "coverage.2/report.txt.2": b"net 50\n",
            "shots/deep/fail.png/old.txt": b"older", "shots/deep/fail.png.2": b"\x89PNG 50"})

    def test_a_file_that_cannot_be_moved_is_named(self):
        self.begin_price()
        with mock.patch("shutil.move", side_effect=OSError("held")):
            self.refuses("coverage/report.txt", *self.gate())
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        self.assertEqual((self.repo / "coverage/report.txt").read_bytes(), b"net 40\n")

    def test_a_file_behind_a_link_is_not_moved(self):
        self.begin_price()
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "a.txt").write_text("not ours", encoding="utf-8")
        build.link_dir(self.repo / "linked", outside)
        with self.assertRaisesRegex(ValueError, "linked/a.txt"):
            verify.set_aside(self.repo, ["linked/a.txt"], self.run / "logs/T1-left")
        build.unlink_dir(self.repo / "linked")
        self.assertEqual((outside / "a.txt").read_text(encoding="utf-8"), "not ours")

    def test_the_run_folder_ignores_them(self):
        self.begin_price()
        ignore = self.run / ".gitignore"
        lines = [f"/logs/{tid}-left/" for tid in ("T1", "T2", "R1", "suite")]
        self.assertEqual([line for line in lines if line not in ignore.read_text(encoding="utf-8").splitlines()], [])
        kept = [line for line in ignore.read_text(encoding="utf-8").splitlines() if line not in lines]
        ignore.write_text("\n".join(kept) + "\n", encoding="utf-8")  # as a run of an older version has it
        self.passes(*self.gate(), ["coverage/report.txt", "shots/deep/fail.png"])

    def test_the_briefs_tell_the_agent_to_clear_up(self):
        for name in ("implement", "fix"):
            text = (briefs.BRIEFS / f"{name}.md").read_text(encoding="utf-8")
            self.assertRegex(text, r"your own test run (?:has )?wrote?[^.]*, delete it and run the gate again")


class HooksThatLeaveSomething(LeftCase):
    """The hook ends well, and yet the tree differs from what it was."""

    def prepare(self, hook, files="src/a.py, src/b.py"):
        self.small(build.block("T1", files=files), build.block("T2"))
        self.hook(hook)
        self.write("src/a.py", "a=1\n")

    def test_a_cache_file_is_moved(self):
        self.prepare("echo cache > .eslintcache\n")
        self.passes(*self.gate(), [".eslintcache"])
        self.assertEqual((self.committed(), self.lying("T1")), (["src/a.py"], {".eslintcache": b"cache\n"}))
        self.write("src/t2.py", "x = 1\n")
        self.passes(*self.gate("T2"), [".eslintcache"], "T2")

    def test_a_rewritten_file_that_was_not_staged_is_tested_and_committed(self):
        self.prepare("if [ -e src/a.py ]; then echo 'a = 1' > src/a.py; echo 'b = 1' > src/b.py; fi\n")
        self.passes(*self.gate(), [])
        self.assertEqual((build.git(self.repo, "show", "HEAD:src/a.py"), self.committed()), ("a = 1", ["src/a.py", "src/b.py"]))
        self.assertEqual((self.repo / "src/a.py").read_bytes(), b"a = 1\n")
        self.assertEqual(self.ledger()[0]["commit"], build.git(self.repo, "rev-parse", "HEAD"))
        self.write("src/t2.py", "x = 1\n")
        self.assertEqual(self.gate("T2")[1].get("passed"), ["T2"])

    def test_a_formatter_that_stages_and_leaves_a_cache(self):
        self.prepare("echo cache > .eslintcache\n" + briefs.FORMAT.format("git add src/a.py"))
        self.passes(*self.gate(), [".eslintcache"])
        self.assertEqual(build.git(self.repo, "show", "HEAD:src/a.py"), "a = 1")

    def test_a_refusing_hook_that_leaves_a_file(self):
        self.prepare("echo cache > .eslintcache\nexit 1\n")
        code, out = self.gate()
        self.assertEqual((code, out["failed"], out.get("left"), out["stray"]), (1, ["T1"], [".eslintcache"], []), out)
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.brief(tid="T1")

    def test_a_cache_file_that_cannot_be_moved_takes_the_commit_back(self):
        self.prepare("echo cache > .eslintcache\n")
        with mock.patch("shutil.move", side_effect=OSError("held")):
            self.refuses(".eslintcache", *self.gate())
        self.assertEqual(self.dirty().splitlines(), ["?? .eslintcache", "?? src/a.py"])
        (self.repo / ".eslintcache").unlink()
        self.passes(*self.gate(), [".eslintcache"])


if __name__ == "__main__":
    unittest.main()
