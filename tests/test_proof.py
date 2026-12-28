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
# Dies at the start of the given rerun, as a killed gate would: no exception handler and no cleanup runs.
KILLED = """import os, sys
sys.path.insert(0, sys.argv.pop(1))
import vafer_build, vafer_proof
real, left = vafer_proof.run_cmd, [int(sys.argv.pop(1))]
def run_cmd(*args):
    left[0] -= 1
    return real(*args) if left[0] else os._exit(9)
vafer_proof.run_cmd = run_cmd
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

    def kill(self, at=1):
        out = subprocess.run([sys.executable, "-c", KILLED, str(build.SCRIPT.parent), str(at), "gate", str(self.run),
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

    def test_a_new_module_without_functions_is_weak_and_the_reason_names_it(self):
        self.begin()
        self.write("price.py", "TEN = 10\n")
        self.write("tests/test_price.py", REAL.replace("import net", "import TEN").replace("net(50), 40", "TEN, 10"))
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        result = self.ledger()[-1]["proof"]
        self.assertEqual(result["result"], "weak")
        self.assertIn("No module named 'price'", result["reason"])
        self.assertNotIn("\n", result["reason"])
        self.assertFalse(self.log("T1-emptied").exists())

    def test_a_hang_without_the_change_ends_inside_the_limit_and_is_weak(self):
        self.price("import time\n" + REAL.replace("self.assert", "time.sleep(0 if net(50) == 40 else 60)\n        self.assert"))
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

    def test_a_tracked_file_changed_by_the_second_run_is_refused(self):
        self.price(REAL.replace("self.assert", "net(50) == 50 and open('README.md', 'w').close()\n        self.assert"))
        code, out = self.gate()
        self.assertEqual((code, out.get("error")),
                         (2, "the test changed files outside its task when it ran without the change: README.md"), out)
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
        self.assertIn("Not run without the change: alias.md", self.log().read_text(encoding="utf-8"))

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


DISCOUNT = "def discount(price, percent):\n    return price - price * percent / 100\n"
DISCOUNT_RUN = "python -m unittest discover -s tests -p test_discount.py"


def case(imports, *lines):
    return (f"import unittest\n{imports}\n\n\nclass Case(unittest.TestCase):\n    def test_it(self):\n"
            + "".join(f"        {line}\n" for line in lines))


class EmptiedTest(ProofCase):
    def new(self, source, *lines, imports="from discount import discount", name="discount.py", run=DISCOUNT_RUN):
        """The task adds a module or changes the committed one, plus a test."""
        self.begin(files=f"{name}, tests/test_discount.py", run=run)
        self.write(name, "")
        (self.repo / name).write_bytes(source if isinstance(source, bytes) else source.encode("utf-8"))
        self.write("tests/test_discount.py", case(imports, *lines))

    def result(self, expected, code=0):
        got, out = self.gate()
        self.assertEqual(got, code, out)
        entry = self.ledger()[-1]
        self.assertEqual(entry["proof"]["result"], expected, entry)
        self.assertNotIn("\n", entry["proof"]["reason"])
        return entry

    def test_a_test_that_ignores_the_new_function_is_refused(self):
        source = "def discount(price, percent):\n    return price + percent\n"
        self.new(source, "discount(200, 10)", "self.assertTrue(True)")
        entry = self.result("vacuous", code=1)
        self.assertEqual(entry["reason"], "the test passes with discount emptied, so it proves nothing: "
                                          "assert what they return or change")
        self.assertEqual((entry["status"], entry["result"], entry["commit"]), ("fail", "FAIL", None))
        self.assertEqual(entry["proof"]["exit"], 0)
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual((self.repo / "discount.py").read_text(encoding="utf-8"), source)

    def test_a_test_of_the_new_function_is_proven(self):
        self.new(DISCOUNT, "self.assertEqual(discount(200, 10), 180)")
        entry = self.result("proven")
        self.assertEqual(entry["proof"]["reason"], "with discount emptied: AssertionError: None != 180")
        self.assertEqual(entry["proof"]["exit"], 1)
        self.assertIn("None != 180", self.log("T1-emptied").read_text(encoding="utf-8"))
        self.assertIn("No module named", self.log().read_text(encoding="utf-8"))
        self.assertEqual(self.committed(), ["discount.py", "tests/test_discount.py"])
        self.assertEqual(build.git(self.repo, "show", "HEAD:discount.py"), DISCOUNT.strip())
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")

    def test_an_error_on_the_empty_result_counts_when_the_test_ran(self):
        self.new(DISCOUNT, "self.assertEqual(round(discount(200, 10)), 180)")
        self.assertIn("TypeError", self.result("proven")["proof"]["reason"])

    def test_only_added_or_changed_functions_are_emptied(self):
        old = "RATE = 2\n\n\ndef full(p):\n    return p * RATE\n\n\ndef half(p):\n    return p\n"
        self.commit(**{"discount.py": old})
        self.new(old.replace("return p\n", "return p / 2\n") + "\n\n" + DISCOUNT,
                 "self.assertEqual(full(4), 8)", "self.assertEqual(half(4), 2)",
                 imports="from discount import discount, full, half")
        self.assertIn("with half, discount emptied: AssertionError: None != 2", self.result("proven")["proof"]["reason"])
        self.assertNotIn("None != 8", self.log("T1-emptied").read_text(encoding="utf-8"))

    def test_an_unchanged_neighbour_alone_proves_nothing(self):
        old = "def full(p):\n    return p\n"
        self.commit(**{"discount.py": old})
        self.new(old + "\n\n" + DISCOUNT, "discount(1, 1)", "self.assertEqual(full(4), 4)",
                 imports="from discount import discount, full")
        self.assertIn("with discount emptied", self.result("vacuous", code=1)["reason"])

    def test_methods_async_functions_properties_and_constants(self):
        source = ("import asyncio\n\n\nclass Cart:\n    def __init__(self, n):\n        self.n = n\n\n"
                  "    @property\n    def total(self):\n        return self.n\n\n    @total.setter\n"
                  "    def total(self, n):\n        self.n = n\n\n    async def pay(self):\n        return self.n\n\n\n"
                  "def limit():\n    return 3\n\n\nLIMIT = limit()\n")
        checks = ("Cart(2).total, 2", "asyncio.run(Cart(2).pay()), 2", "LIMIT, 3")
        self.new(source, *(line for check in checks for line in ("with self.subTest():", f"    self.assertEqual({check})")),
                 imports="from discount import LIMIT, Cart, asyncio")
        self.assertIn("Cart.__init__, Cart.total, Cart.pay, limit emptied", self.result("proven")["proof"]["reason"])
        log = self.log("T1-emptied").read_text(encoding="utf-8")
        self.assertEqual(re.findall("^AssertionError: .*", log, re.M),
                         [f"AssertionError: None != {n}" for n in (2, 2, 3)])
    def test_a_module_that_cannot_be_loaded_with_empty_functions_stays_weak(self):
        self.new("def limits():\n    return {'low': 3}\n\n\nassert limits()\nLOW = limits()['low']\n",
                 "self.assertEqual(LOW, 3)", imports="from discount import LOW", run="python -m unittest tests/test_discount.py")
        reason = self.result("weak")["proof"]["reason"]
        self.assertIn("No module named 'discount'", reason)
        self.assertIn("limits emptied", reason)
        self.assertTrue(self.log("T1-emptied").exists())

    def test_what_shows_that_the_test_ran_with_empty_functions(self):
        weak = {"result": "weak", "reason": "no module", "exit": 1, "seconds": 0.1}
        cases = (("ERROR: test_a (unittest.loader._FailedTest.test_a)\nImportError: Failed to import test module: test_a\n"
                  "AssertionError\n\nRan 1 test in 0.0s", "weak"),
                 ("ERROR: test_a (test_a.A)\nTypeError: no\n\nRan 1 test in 0.0s", "proven"),
                 ("ERROR: setUpClass (test_a.A)\nTypeError: no\n\nRan 0 tests in 0.0s", "weak"),
                 ("___ ERROR collecting tests/test_a.py ___\nE   AssertionError\n=== 1 error in 0.1s ===", "weak"),
                 ("E   assert None == 180\n=== 1 failed, 2 passed in 0.1s ===", "proven"),
                 ("E   TypeError: no\n1 failed in 0.1s", "proven"), ("E   TypeError: no\n1 error in 0.1s", "weak"),
                 ("Traceback (most recent call last):\nTypeError: no", "weak"), ("AssertionError: no", "proven"))
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"
            for output, expected in cases:
                with self.subTest(output):
                    log.write_text(f"$ run\n{output}\n", encoding="utf-8")
                    self.assertEqual(proof.emptied_verdict(weak, ["a"], log, 1, 0.5)["result"], expected)
        self.assertEqual(proof.emptied_verdict(weak, ["a"], log, None, 0.5)["result"], "weak")
    def test_a_test_kept_in_an_ordinary_file_is_not_emptied(self):
        """Its functions are the test: without their bodies any test would pass."""
        self.begin(files="discount.py, check_discount.py", run="python check_discount.py")
        self.write("discount.py", DISCOUNT)
        check = "from discount import discount\n\n\ndef main():\n    assert discount(200, 10) == 180\n\n\nmain()\n"
        self.write("check_discount.py", check)
        self.assertIn("with discount emptied: AssertionError", self.result("proven")["proof"]["reason"])

    def test_files_that_cannot_be_emptied_stay_weak_without_a_log(self):
        sources = {"broken.py": b"def broken(:\n", "rate.py": b"RATE = 3\n", "binary.py": b"\x00\xff",
                   "later.py": b'def later():\n    """Soon."""\n', "notes.txt": b"def f(): return 1\n"}
        self.begin(files=", ".join([*sources, "tests/test_discount.py"]), run=DISCOUNT_RUN)
        for name, source in sources.items():
            (self.repo / name).write_bytes(source)
        self.write("tests/test_discount.py", case("from rate import RATE", "self.assertEqual(RATE, 3)"))
        self.result("weak")
        self.assertFalse(self.log("T1-emptied").exists())
    def test_emptied_source(self):
        """The old and new source in, the emptied source and the names out."""
        old = b"def same():\n    return 1\n\ndef edited():\n    return 1\n"
        new = ("# -*- coding: latin-1 -*-\r\nNAME = '\xe7'\r\nif NAME:\r\n    def edited():\r\n        return 2\r\n"
               "def same():\r\n    return 1\r\nclass A:\r\n    class B:\r\n        def m(self):\r\n"
               "            'Kept.'\r\n            def inner():\r\n                return 1\r\n            return inner\r\n"
               "        def stub(self): ...\r\n        def none(self):\r\n            return None\r\n").encode("latin-1")
        source, names = proof.empty_functions(old, new)
        self.assertEqual(names, ["edited", "A.B.m"])
        text = source.decode("utf-8")
        self.assertIn("NAME = '\xe7'", text)
        space = {}
        exec(compile(source, "x", "exec"), space)
        self.assertEqual((space["same"](), space["edited"](), space["A"].B().m()), (1, None, None))
        self.assertEqual(space["A"].B.m.__doc__, "Kept.")
        self.assertIsNone(proof.empty_functions(new, new))
        deep = b"def f(): return 1\nx = " + b"+".join([b"1"] * 50000)
        self.assertIsNone(proof.empty_functions(None, deep))
        self.assertEqual(proof.empty_functions(b"def broken(:", old)[1], ["same", "edited"])

    def prepare(self, line):
        build.git(self.repo, "config", "core.autocrlf", "true")
        self.commit(**{"discount.py": "def full(p):\n    return p\n"})
        self.new(("# -*- coding: latin-1 -*-\r\nSIGN = '\xe7'\r\n" + DISCOUNT + "\n\ndef full(p):\n    return p\n").encode("latin-1"),
                 "Path('seen.txt').exists()", line, imports="from pathlib import Path\nfrom discount import discount")
        (self.repo / "discount.py").chmod(0o755)
        build.git(self.repo, "add", "discount.py")
        self.before, self.index = self.snapshot(), build.git(self.repo, "ls-files", "-s")

    def assert_untouched(self):
        self.assertEqual(self.snapshot(), self.before)
        self.assertEqual(build.git(self.repo, "ls-files", "-s"), self.index)
        self.assertFalse((self.run / "removed.json").exists())

    def test_every_file_comes_back_after_the_emptied_run(self):
        self.prepare("discount(1, 1)")
        self.result("vacuous", code=1)
        self.assert_untouched()
        with mock.patch.object(proof, "run_cmd", side_effect=[(1, 0.1), KeyboardInterrupt]) as ran, \
                mock.patch.object(proof, "verdict", return_value={"result": "weak", "reason": "x", "exit": 1, "seconds": 0.1}), \
                self.assertRaises(KeyboardInterrupt):
            self.gate()
        self.assertEqual(ran.call_count, 2)
        self.assert_untouched()

    def test_a_crash_in_the_emptied_run_is_repaired(self):
        self.prepare("self.assertEqual(discount(200, 10), 180)")
        self.kill(at=2)
        self.assertIn("return None", (self.repo / "discount.py").read_text(encoding="utf-8"))
        self.assertEqual(self.cli("status", self.run)[1]["interrupted"]["files"], ["discount.py"])
        self.cli("start", self.run, self.run / "plan.md", self.repo)
        self.assert_untouched()
        self.assertNotIn("replaced later edits", self.cli("doctor", self.run)[1]["events"][-2]["reason"])
        self.result("proven")
        self.assertEqual(self.snapshot(), self.before)


class ReviewTest(ProofCase):
    """What package and status make of the proof entries, on a run with one task of each kind."""
    WEAK = {"met": True, "evidence": "tests/test_x.py:3 compares the header"}

    def build(self):
        exists = lambda name: f"python -c \"import os; assert os.path.exists('{name}')\""  # noqa: E731
        opens = "python -c \"open('b.txt').close()\""
        code, out = self.start(build.plan(build.block("T1", files="a.txt", run=exists("a.txt"), proof=None),
                                          build.block("T2", files="b.txt", run=opens, proof=None),
                                          build.block("T3", files="c.txt", proof="exempt: docs only")))
        self.assertEqual(code, 0, out)
        for tid, name in (("T1", "a.txt"), ("T2", "b.txt"), ("T3", "c.txt")):
            self.write(name, "x\n")
            code, out = self.cli("gate", self.run, "--tasks", tid)
            self.assertEqual(code, 0, out)
        self.reason = self.ledger()[1]["proof"]["reason"]
        self.assertIn("FileNotFoundError", self.reason)
        self.report = {"proven": ["T1"], "weak": {"T2": self.reason}, "exempt": {"T3": "docs only"}, "unrecorded": []}

    def status(self, expected, **fields):
        (self.run / "review.json").write_text(json.dumps({"head": self.head, "findings": [], **fields}), encoding="utf-8")
        code, out = self.cli("status", self.run)
        self.assertEqual((out["result"], code), (expected, int(expected != "PASS")), out)
        self.assertTrue(out["line"].endswith(f" tests proven, {expected}"), out["line"])
        return out

    def test_a_weak_task_waits_for_the_reviewer(self):
        self.build()
        package = self.cli("package", self.run)[1]
        self.assertEqual(package["proof"], self.report)
        self.head = package["head"]
        for weak in ({}, {"proof": {"T1": self.WEAK}}, {"proof": {"T2": {"met": True}}},
                     {"proof": {"T2": {"met": True, "evidence": " "}}}, {"proof": {"T2": "fine"}}):
            with self.subTest(weak):
                out = self.status("INCOMPLETE", **weak)
                self.assertEqual(len(out["reasons"]), 1, out["reasons"])
                self.assertIn("T2", out["reasons"][0])
                self.assertEqual(out["proof"], self.report)
                self.assertTrue(out["line"].endswith(", 1/2 tests proven, INCOMPLETE"), out["line"])
        self.assertEqual(self.status("PASS", proof={"T2": self.WEAK})["proof"], self.report)
        self.assertIn("T2", self.status("FAIL", proof={"T2": {**self.WEAK, "met": False}})["reasons"][0])
        self.assertEqual(self.status("INCOMPLETE", proof=["T2"])["review"], "invalid")
        self.head = "old"
        self.status("INCOMPLETE", proof={"T2": self.WEAK})

    def test_a_rejected_exemption_an_older_entry_and_an_unbuilt_task(self):
        self.build()
        self.head = self.cli("package", self.run)[1]["head"]
        out = self.status("FAIL", proof={"T2": self.WEAK, "T3": {"met": False, "evidence": "c.txt is read by the app"}})
        self.assertEqual((out["proof"]["exempt"], list(out["proof"]["weak"])), ({}, ["T2", "T3"]))
        self.assertIn("docs only", out["proof"]["weak"]["T3"])
        self.assertIn(", 1/3 tests proven, ", out["line"])
        path = self.run / "ledger.jsonl"
        entries = self.ledger()[:2]
        del entries[0]["proof"]
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        out = self.status("INCOMPLETE", proof={"T2": self.WEAK})
        self.assertEqual(out["proof"], {"proven": [], "weak": {"T2": self.reason}, "exempt": {}, "unrecorded": ["T1"]})
        self.assertIn(", 0/2 tests proven, ", out["line"])  # T3 is not built yet, but its plan leaves it out

    def risky(self, proof=None):
        run = "python -c \"import os; assert os.path.exists('src/t1.py')\""
        text = build.plan(build.block("T1", run=run, proof=proof)).replace("Do:", "Risk: high\nDo:")
        self.assertEqual(self.start(text)[0], 0)
        self.write("src/t1.py", "a=1")
        self.assertEqual(self.gate()[0], 0)
        review = dict(task="T1", commit=self.ledger()[-1]["commit"], reviewer="other", independent=True, met=True,
                      evidence="read the assertion", red="the file is missing")
        (self.run / "logs/T1-review.json").write_text(json.dumps(review), encoding="utf-8")
        return lambda: self.cli("status", self.run)[1]["pending_reviews"]

    def test_the_removal_log_is_the_failing_evidence_of_a_risky_task(self):
        pending = self.risky()
        self.assertFalse(self.log("T1-red").exists())
        self.assertEqual(pending(), [])
        self.log().unlink()
        self.assertEqual(pending(), ["T1"])
        self.log("T1-red").write_text("the failure seen by hand", encoding="utf-8")
        self.assertEqual(pending(), [])
        self.log("T1").write_text("", encoding="utf-8")
        self.assertEqual(pending(), ["T1"])

    def test_an_exempt_risky_task_needs_its_passing_log_and_the_review(self):
        pending = self.risky(proof="exempt: refactor")
        self.assertFalse(self.log().exists())
        self.assertEqual(pending(), [])
        self.log("T1").unlink()
        self.assertEqual(pending(), ["T1"])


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
                proof.put_back(repo, repo, {"files": {"blocked.txt": entry, "new.txt": entry}}, [])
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
