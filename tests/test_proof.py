"""The gate reruns a task's test without the task's change, and puts every file back exactly."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import test_build as build
import vafer_proof as proof

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
RUN = "python -m unittest discover -s tests -p test_price.py"
OLD = "def net(p):\n    return p\n"
NEW = "def net(p):\n    return p - 10\n"
CASE = "import unittest\nfrom price import net\n\n\nclass Price(unittest.TestCase):\n    def test_net(self):\n        "
REAL = CASE + "self.assertEqual(net(50), 40)\n"
VACUOUS = CASE + "net(5)\n        self.assertTrue(True)\n"
# Dies at the start of the second run, as a killed gate would: no exception handler and no cleanup runs.
KILLED = """import os, sys
sys.path.insert(0, sys.argv.pop(1))
import vafer_build, vafer_proof
vafer_proof.run_cmd = lambda *a: os._exit(9)
vafer_build.main(sys.argv[1:])
"""


class ProofCase(build.RepoCase):
    def commit(self, **files):
        for name, text in files.items():
            self.write(name, text)
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")

    def begin(self, files="price.py, tests/test_price.py", run=RUN, field=None):
        code, out = self.start(build.plan(build.block("T1", "Take ten off", files=files, run=run, proof=field)))
        self.assertEqual(code, 0, out)
        self.head = build.git(self.repo, "rev-parse", "HEAD")

    def price(self, test, field=None):
        """HEAD holds price.py; the task changes it and adds a test."""
        self.commit(**{"price.py": OLD})
        self.begin(field=field)
        self.write("price.py", NEW)
        self.write("tests/test_price.py", test)

    def gate(self, *extra):
        return self.cli("gate", self.run, "--tasks", "T1", *extra)

    def log(self, name="T1-removed"):
        return self.run / "logs" / f"{name}.log"

    def kill(self):
        out = subprocess.run([sys.executable, "-c", KILLED, str(build.SCRIPT.parent), "gate", str(self.run),
                              "--tasks", "T1"], capture_output=True)
        self.assertEqual(out.returncode, 9, out)
        self.assertTrue((self.run / "removed.json").is_file())

    def snapshot(self, *names):
        """Bytes and permission bits of every project file, or of the named ones."""
        paths = [self.repo / n for n in names] or [
            p for p in self.repo.rglob("*") if p.is_file() and not {".git", ".vafer"} & set(p.relative_to(self.repo).parts)]
        return {p.relative_to(self.repo).as_posix(): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
                if p.exists() else None for p in paths}


class VerdictTest(ProofCase):
    def test_a_test_that_passes_without_the_change_is_refused(self):
        self.price(VACUOUS)
        code, out = self.gate()
        self.assertEqual(code, 1, out)
        self.assertEqual(out["results"][0]["reason"],
                         "the test passes without the change, so it proves nothing: assert the new behaviour")
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        entry = self.ledger()[-1]
        self.assertEqual((entry["status"], entry["result"], entry["commit"]), ("fail", "FAIL", None))
        self.assertEqual((entry["proof"]["result"], entry["proof"]["exit"]), ("vacuous", 0))

    def test_a_failed_assertion_without_the_change_proves_the_test(self):
        self.price(REAL)
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        entry = self.ledger()[-1]
        self.assertEqual((entry["proof"]["result"], entry["proof"]["exit"]), ("proven", 1))
        self.assertGreater(entry["proof"]["seconds"], 0)
        self.assertEqual(entry["proof"]["reason"], "AssertionError: 50 != 40")
        self.assertEqual(out["results"][0]["proof"], entry["proof"])
        self.assertIn("AssertionError", self.log().read_text(encoding="utf-8"))
        self.assertEqual(self.committed(), ["price.py", "tests/test_price.py"])
        self.assertFalse((self.run / "removed.json").exists())
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")

    def test_a_new_module_is_weak_and_the_reason_names_it(self):
        self.begin()
        self.write("price.py", NEW)
        self.write("tests/test_price.py", REAL)
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        result = self.ledger()[-1]["proof"]
        self.assertEqual(result["result"], "weak")
        self.assertIn("No module named 'price'", result["reason"])
        self.assertNotIn("\n", result["reason"])

    def test_a_hang_without_the_change_ends_inside_the_limit_and_is_weak(self):
        self.price("import time\n" + REAL.replace("self.assert", "time.sleep(60 if net(50) == 50 else 0)\n        self.assert"))
        code, out = self.gate("--timeout", "6")
        self.assertEqual(code, 0, out)
        result = self.ledger()[-1]["proof"]
        self.assertEqual((result["result"], result["exit"]), ("weak", None))
        self.assertLess(result["seconds"], 30)

    def test_the_limit_follows_the_first_run_and_never_exceeds_the_gate_timeout(self):
        self.price(REAL)
        task = json.loads((self.run / "run.json").read_text(encoding="utf-8"))["tasks"][0]
        for seconds, timeout, expected in ((1, 600, 60), (40, 600, 150), (300, 600, 600), (1, 20, 20)):
            with self.subTest(seconds=seconds, timeout=timeout), \
                    mock.patch.object(proof, "run_cmd", side_effect=lambda c, r, log, t: (None, t)) as ran:
                proof.check(str(self.repo), self.run, task, seconds, timeout)
                self.assertEqual(ran.call_args.args[3], expected)

    def test_an_undeclared_file_left_by_the_second_run_is_refused(self):
        self.price(REAL.replace("self.assert", "net(50) == 50 and open('left behind.txt', 'w').close()\n        self.assert"))
        code, out = self.gate()
        self.assertEqual(code, 2, out)
        self.assertIn("left behind.txt", out["error"])
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        self.assertFalse((self.run / "ledger.jsonl").exists())
        self.assertFalse((self.run / "removed.json").exists())
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)

    def test_a_link_in_head_cannot_be_put_back_and_is_weak(self):
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=self.repo, input=b"README.md",
                              capture_output=True, check=True).stdout.decode().strip()
        build.git(self.repo, "update-index", "--add", "--cacheinfo", f"120000,{blob},alias.md")
        build.git(self.repo, "commit", "-q", "-m", "link")
        build.git(self.repo, "checkout", "-q", "--", "alias.md")
        self.begin(files="alias.md", run=build.OK)
        (self.repo / "alias.md").unlink()
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ledger()[-1]["proof"]["result"], "weak")
        self.assertIn("alias.md", self.ledger()[-1]["proof"]["reason"])

    def test_what_counts_as_a_failed_assertion(self):
        proven = ("FAIL: test_net (test_price.Price)", "AssertionError: 50 != 40", "AssertionError",
                  "java.lang.AssertionError: expected 1", "org.opentest4j.AssertionFailedError: expected: <1>",
                  "    java.lang.AssertionError at PriceTest.java:12",
                  "AssertionError [ERR_ASSERTION]: Expected values", "  code: 'ERR_ASSERTION',", "E   assert 50 == 40",
                  "E       assert net(50) == 40", "    --- FAIL: TestNet/ten (0.00s)", "Failed asserting that 50 is 40.",
                  "thread 'net' panicked at src/lib.rs:3:5:", "    \x1b[2mexpect(\x1b[22mreceived\x1b[2m)\x1b[22m.toBe(40)",
                  "  Assert.Equal() Failure: Values differ")
        weak = ("ModuleNotFoundError: No module named 'price'", "    with self.assertRaises(AssertionError):",
                "    except AssertionError:", "FAIL\tprice [build failed]", "FAILED (errors=1)",
                "error[E0432]: unresolved import `price`", "")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"
            for line, expected in [(x, "proven") for x in proven] + [(x, "weak") for x in weak]:
                log.write_text(f"$ echo AssertionError: x\nsome output\n{line}\n", encoding="utf-8")
                with self.subTest(line):
                    found = proof.verdict(log, 1, 0.5)
                    self.assertEqual(found["result"], expected, found)
                    self.assertEqual((found["exit"], found["seconds"]), (1, 0.5))
            log.write_text("$ x\nRan 0 tests in 0.0s\n", encoding="utf-8")
            for code in (0, 5):
                self.assertEqual(proof.verdict(log, code, 0.5)["result"], "weak")

    def test_test_paths(self):
        for path in ("test/a.py", "src/tests/data.json", "src/__tests__/a.js", "pkg/testdata/x", "test_a.py", "a/test_b.c.py",
                     "a_test.go", "src/a.test.ts", "a.spec.js", "a_spec.rb", "conftest.py", "x/PriceTest.java",
                     "PriceTests.cs"):
            self.assertTrue(proof.is_test(path), path)
        for path in ("price.py", "latest.py", "src/contest.py", "testing/a.py", "tests.py", "attest/a.py", "spec.md",
                     "my_conftest.py", "test_notes", "docs/tests-guide.md"):
            self.assertFalse(proof.is_test(path), path)


class ExemptTest(ProofCase):
    def test_a_named_reason_skips_the_second_run(self):
        self.price(VACUOUS, field="exempt: refactor")
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ledger()[-1]["proof"], {"result": "exempt", "reason": "refactor"})
        self.assertFalse(self.log().exists())

    def test_only_tests_changed(self):
        self.commit(**{"price.py": OLD})
        self.begin()
        self.write("tests/test_price.py", VACUOUS)
        self.assertEqual(self.gate()[0], 0)
        self.assertEqual(self.ledger()[-1]["proof"], {"result": "exempt", "reason": "only tests changed"})
        self.assertFalse(self.log().exists())

    def test_lint_accepts_only_exempt_with_a_reason(self):
        flags = lambda field: [f["kind"] for f in build.vb.lint_text(build.plan(build.block("T1", proof=field)))["flags"]]
        for bad in ("exempt:", "exempt", "skip", "", "exempt: -", "refactor", "exempt: ``"):
            self.assertEqual(flags(bad), ["bad-proof"], bad)
        for good in (None, "exempt: refactor", "Exempt: yalnızca belge", "`exempt: docs only`"):
            self.assertEqual(flags(good), [], good)
        self.assertEqual(flags("exempt: TODO"), ["placeholder"])


PROBE = """import os, time
from pathlib import Path
for name in {names!r}:
    path = Path(name)
    print(name.encode("unicode_escape").decode(), path.read_bytes().hex() if path.exists() else "absent",
          oct(path.stat().st_mode & 0o777) if path.exists() else "", flush=True)
if Path("gone.txt").exists():  # the change is not there
    {without}
"""


class RestoreTest(ProofCase):
    NAMES = ("price.py", "pkg/new/deep.py", "gone.txt", "crlf.txt", "veri/ölçü.bin", "run.sh")
    HEAD = {"price.py": b"old\n", "gone.txt": b"kept in HEAD\n", "crlf.txt": b"one\r\ntwo\r\n",
            "veri/ölçü.bin": b"\x00\xfe\r\n\x80", "run.sh": b"#!/bin/sh\r\n"}
    TASK = {"price.py": b"new\n", "pkg/new/deep.py": b"x = 1\n", "crlf.txt": b"one\r\ntwo\r\nthree\nfour\r\n",
            "veri/ölçü.bin": b"\xff\x00\r\n\n\x81", "run.sh": b"#!/bin/sh\necho hi\n"}

    def prepare(self, without):
        build.git(self.repo, "config", "core.autocrlf", "true")
        for name, data in self.HEAD.items():
            self.write(name, "")
            (self.repo / name).write_bytes(data)
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        self.begin(files=", ".join([*self.NAMES, "tests/test_probe.py"]), run="python tests/test_probe.py")
        (self.repo / "gone.txt").unlink()
        for name, data in self.TASK.items():
            self.write(name, "")
            (self.repo / name).write_bytes(data)
        (self.repo / "run.sh").chmod(0o755)
        build.git(self.repo, "add", "price.py")  # staged by the implementer
        self.write("tests/test_probe.py", PROBE.format(names=self.NAMES, without=without))
        self.before, self.index = self.snapshot(), build.git(self.repo, "diff", "--cached", "--binary")
        self.assertIn("price.py", self.index)

    def assert_untouched(self):
        self.assertEqual(self.snapshot(), self.before)
        self.assertEqual(build.git(self.repo, "diff", "--cached", "--binary"), self.index)
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertFalse((self.run / "removed.json").exists())

    def test_the_second_run_sees_head_and_a_pass_restores_everything(self):
        self.prepare("pass")
        self.assertEqual(self.gate()[0], 1)
        self.assertEqual(self.ledger()[-1]["proof"]["result"], "vacuous")
        self.assert_untouched()
        seen = self.log().read_text(encoding="utf-8")
        for name in self.NAMES:
            data = self.HEAD.get(name)
            if name in ("price.py", "gone.txt"):
                data = data.replace(b"\n", b"\r\n")  # what a checkout under core.autocrlf=true writes
            self.assertIn(name.encode("unicode_escape").decode() + " " + (data.hex() if data else "absent"), seen)
        if os.name != "nt":
            self.assertRegex(seen, r"run\.sh \w+ 0o6\d\d")

    def test_after_a_fail_the_commit_holds_the_same_files(self):
        self.prepare("raise AssertionError('no change')")
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ledger()[-1]["proof"]["result"], "proven")
        self.assertEqual(self.snapshot(), self.before)
        self.assertEqual(build.git(self.repo, "diff", "--cached"), "")
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")
        self.assertEqual(len(self.committed()), 7)

    def test_after_a_timeout(self):
        self.prepare("time.sleep(60)")
        self.assertEqual(self.gate("--timeout", "6")[0], 0)
        self.assertEqual(self.ledger()[-1]["proof"]["result"], "weak")
        self.assertEqual(self.snapshot(), self.before)

    def test_after_an_exception(self):
        self.prepare("pass")
        with mock.patch.object(proof, "run_cmd", side_effect=OSError("no shell")):
            code, out = self.gate()
        self.assertEqual((code, out["error"]), (2, "no shell"))
        self.assert_untouched()
        with mock.patch.object(proof, "run_cmd", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.gate()
        self.assert_untouched()

    def test_declared_files_the_second_run_rewrites_come_back_too(self):
        self.prepare("[Path(n).write_text('x') for n in ('price.py', 'tests/test_probe.py')]; Path('pkg').mkdir()")
        self.assertEqual(self.gate()[0], 1)
        self.assert_untouched()

    def test_a_crash_is_repaired_by_start_gate_and_package(self):
        self.prepare("raise AssertionError")
        for command in (("start", self.run, self.run / "plan.md", self.repo), ("package", self.run),
                        ("gate", self.run, "--tasks", "T1", "--blocked", "T1")):
            with self.subTest(command[0]):
                self.kill()
                self.assertEqual((self.repo / "price.py").read_bytes(), b"old\r\n")
                self.assertFalse((self.repo / "pkg").exists())
                self.cli(*command)
                self.assert_untouched()
        self.kill()
        self.assertEqual(self.gate()[0], 0)
        self.assertEqual(self.snapshot(), self.before)

    def test_reading_commands_report_a_crash_and_change_nothing(self):
        self.prepare("pass")
        self.kill()
        marker = self.run / "removed.json"
        files, record = self.snapshot(), marker.read_bytes()
        for command in ("status", "doctor", "finish"):
            with self.subTest(command):
                out = self.cli(command, self.run)[1]
                self.assertEqual(out["interrupted"]["marker"], str(marker.resolve()))
                self.assertEqual((out["interrupted"]["task"], set(out["interrupted"]["files"])), ("T1", set(self.NAMES)))
                self.assertEqual((self.snapshot(), marker.read_bytes()), (files, record))
        out = self.cli("status", self.run)[1]
        self.assertEqual(out["result"], "INCOMPLETE")
        self.assertIn("removed.json", " ".join(out["reasons"]))


class PutTest(unittest.TestCase):
    def test_a_read_only_file_is_replaced_removed_and_returned_with_its_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / "a/b/locked.txt"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"new")
            path.chmod(0o444)
            before = proof.on_disk(path)
            proof.put(root, path, (b"old", before[1]))
            self.assertEqual(proof.on_disk(path), (b"old", before[1]))
            proof.put(root, path, None)
            self.assertEqual(list(root.iterdir()), [])
            proof.put(root, path, before)
            self.assertEqual(proof.on_disk(path), before)
            path.chmod(0o644)

    def test_a_file_that_cannot_be_written_keeps_the_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            build.git(repo, "init", "-q")
            (repo / "new.txt").write_bytes(b"new")
            blob = build.git(repo, "hash-object", "-w", "new.txt")
            (repo / "new.txt").unlink()
            (repo / "blocked.txt").mkdir()
            (repo / "removed.json").write_text("{}", encoding="utf-8")
            mode = 0o666 if os.name == "nt" else 0o644
            entry = {"new": {"blob": blob, "mode": mode}, "old": None}
            with self.assertRaisesRegex(ValueError, "blocked.txt"):
                proof.put_back(repo, repo, {"files": {"blocked.txt": entry, "new.txt": entry}})
            self.assertEqual((repo / "new.txt").read_bytes(), b"new")  # the others still come back
            self.assertTrue((repo / "removed.json").exists())


class RecoveryTest(ProofCase):
    def test_restore_comes_before_every_other_check(self):
        self.price(REAL)
        self.kill()
        (self.run / "plan.md").write_text("no plan", encoding="utf-8")
        self.assertEqual(self.cli("start", self.run, self.run / "plan.md", self.repo)[0], 1)
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        text = build.plan(build.block("T1", "Take ten off", files="price.py, tests/test_price.py", run=RUN, proof=None))
        for command in (("gate", self.run, "--tasks", "T9"), ("package", self.run)):
            (self.run / "plan.md").write_text(text, encoding="utf-8")
            self.kill()
            (self.run / "plan.md").write_text(text + "\nmore", encoding="utf-8")
            self.assertEqual(self.cli(*command)[0], 2)
            self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)

    def test_an_edit_made_after_the_crash_stays_recoverable(self):
        self.price(REAL)
        self.kill()
        self.write("price.py", "edited later\n")
        self.assertEqual(proof.restore(str(self.repo), self.run), ["price.py"])
        self.assertEqual(proof.restore(str(self.repo), self.run), [])
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        event = self.cli("doctor", self.run)[1]["events"][-1]
        self.assertEqual((event["action"], event["task"]), ("restore", "T1"))
        blob = re.search(r"price\.py as git blob ([0-9a-f]{40})", event["reason"])[1]
        self.assertEqual(build.git(self.repo, "cat-file", "blob", blob), "edited later")

    def test_another_branch_is_left_alone(self):
        self.price(REAL)
        self.kill()
        (self.repo / "tests/test_price.py").unlink()
        build.git(self.repo, "switch", "-q", "main")
        for command in (("start", self.run, self.run / "plan.md", self.repo), ("gate", self.run, "--tasks", "T1")):
            code, out = self.cli(*command)
            self.assertEqual(code, 2)
            self.assertIn("vafer-build/2026-12-04-greet", out["error"])
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8").replace("\r", ""), OLD)
        self.assertTrue((self.run / "removed.json").exists())

    def test_a_damaged_or_foreign_marker_writes_nothing(self):
        self.price(REAL)
        self.kill()
        marker = self.run / "removed.json"
        good = json.loads(marker.read_text(encoding="utf-8"))
        outside = {**good, "files": {"../outside.txt": good["files"]["price.py"]}}
        for text in ("{", "[]", '{"files": {}}', json.dumps(outside)):
            marker.write_text(text, encoding="utf-8")
            with self.subTest(text[:20]):
                self.assertEqual(self.gate()[0], 2)
                self.assertTrue(marker.exists())
                self.assertFalse((self.tmp / "outside.txt").exists())
                self.assertEqual(self.cli("doctor", self.run)[1]["interrupted"]["marker"], str(marker.resolve()))

    def test_a_run_started_by_an_older_version_keeps_working(self):
        self.price(REAL)
        ignore, record = self.run / ".gitignore", self.run / "run.json"
        old = [x for x in ignore.read_text(encoding="utf-8").splitlines() if "removed" not in x]
        self.assertLess(len(old), len(ignore.read_text(encoding="utf-8").splitlines()))
        ignore.write_text("\n".join(old), encoding="utf-8")  # no line break at the end
        state = json.loads(record.read_text(encoding="utf-8"))
        del state["tasks"][0]["proof"]
        record.write_text(json.dumps(state), encoding="utf-8")
        code, out = self.gate()
        self.assertEqual((code, out.get("stray")), (0, []), out)
        self.assertEqual(self.ledger()[-1]["proof"]["result"], "proven")
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")


if __name__ == "__main__":
    unittest.main()
