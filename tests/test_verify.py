"""Exercise the packaged scripts in throwaway repositories without an agent or a plugin host."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import test_build as build
else:
    import test_build as build

setUpModule = build.setUpModule
tearDownModule = build.tearDownModule
VERIFY = build.REPOSITORY / "skills/verify/scripts/vafer_verify.py"
SPEC = build.REPOSITORY / "skills/design/references/spec.md"
SUITE = "python -m unittest discover -s tests"


class StandaloneTests(unittest.TestCase):
    def test_skipped_tests_do_not_prove_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "suite.log"
            log.write_text("$ command\nRan 2 tests in 0.01s\nOK (skipped=2)\n", encoding="utf-8")
            self.assertEqual(build.vb.test_result(log, 0), "INCOMPLETE")

    def test_no_git_or_history_required_and_scope_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "tests").mkdir()
            (repo / "tests/test_it.py").write_text(
                "import unittest\nclass Test(unittest.TestCase):\n    def test_it(self): self.assertEqual(3, 3)\n",
                encoding="utf-8")
            for scope, command, expected in (
                ("targeted", SUITE + " -p test_it.py", "PASS"),
                ("full", SUITE, "PASS"),
                ("targeted", SUITE + " -p missing.py", "INCOMPLETE"),
                ("targeted", "", "INCOMPLETE"),
                ("full", build.FAIL, "FAIL"),
            ):
                with self.subTest(scope=scope, command=command):
                    folder = repo / ".vafer/verify/example" / scope
                    proc = subprocess.run([sys.executable, str(VERIFY), str(repo), str(folder),
                                           "--scope", scope, "--command", command], capture_output=True)
                    out = json.loads(proc.stdout)
                    self.assertEqual(proc.returncode, int(expected != "PASS"))
                    self.assertEqual((out["scope"], out["result"]), (scope, expected))
                    self.assertEqual(json.loads((folder / "verify.json").read_text(encoding="utf-8")), out)
                    if command:
                        self.assertTrue(Path(out["log"]).is_file())


EXPORT = '''def export(rows):
    return "month,total\\n" + "".join(f"{month},{total}\\n" for month,total in rows)
'''
TEST_EXPORT = '''import unittest
from export import export
class TestExport(unittest.TestCase):
    def test_january(self):
        self.assertEqual(export([("January", 1)]), "month,total\\nJanuary,1\\n")
    def test_empty(self):
        self.assertEqual(export([]), "month,total\\n")
'''
WRITE = '''from export import export
def save(path, rows):
    path.write_text(export(rows), encoding="utf-8")
'''
TEST_WRITE = '''import unittest, tempfile
from pathlib import Path
from save import save
class TestSave(unittest.TestCase):
    def test_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "missing" / "file.csv"
            with self.assertRaises(FileNotFoundError):
                save(p, [])
            self.assertFalse(p.exists())
'''
PLAN = f"""Goal: Export totals
Suite: {SUITE}
Spec: ./spec.md

## T1: Format
Files: export.py, tests/test_export.py
Covers: AC1, AC2
Produces: export(rows)
Run: {SUITE} -p test_export.py
Do: Test January and empty input, then implement export.

## T2: Save
Needs: T1
Files: save.py, tests/test_save.py
Covers: AC3
Consumes: export(rows)
Run: {SUITE} -p test_save.py
Do: Test a missing folder, then write the file.
"""


class DeliveryTests(build.RepoCase):
    def review(self, **fields):
        record = {"head": self.head, "findings": [], "declined": [], **fields}
        (self.run / "review.json").write_text(json.dumps(record), encoding="utf-8")

    def status(self, expected):
        code, out = self.cli("status", self.run)
        self.assertEqual(out.get("result"), expected, out)
        self.assertEqual(out["ok"], expected == "PASS")
        self.assertEqual(code, int(expected != "PASS"))
        self.assertEqual(json.loads((self.run / "verify.json").read_text(encoding="utf-8")), out)
        self.assertIn(f"**{expected}** · ", Path(out["card"]).read_text(encoding="utf-8"))
        return out

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_real_worker_commands_from_workflow_briefs(self):
        self.run.mkdir(parents=True)
        (self.run / "spec.md").write_bytes(SPEC.read_bytes())
        plan = self.run / "plan.md"
        plan.write_text(PLAN.replace("Do: Test January", "Risk: high\nDo: Test January"), encoding="utf-8")
        args = {k: p.as_posix() for k, p in {"plan": plan, "repo": self.repo, "run": self.run,
                                             "script": build.SCRIPT}.items()}
        scenario = {"args": args, "python": sys.executable,
                    "edits": {"T1": {"tests/test_export.py": TEST_EXPORT, "export.py": EXPORT},
                              "T2": {"tests/test_save.py": TEST_WRITE, "save.py": WRITE}},
                    "evidence": {ac: {"met": True, "evidence": test} for ac, test in
                                 zip(("AC1", "AC2", "AC3"), ("test_january", "test_empty", "test_missing"))}}
        command = ["node", str(build.HARNESS), str(build.WORKFLOW), json.dumps(scenario)]
        played = json.loads(subprocess.check_output(command, cwd=self.repo))
        self.assertEqual(played["result"]["result"], "PASS", played["logs"])
        self.assertIn("check:T1", [c["label"] for c in played["calls"]])
        for call, found in ((played["calls"][1], ["AC1", "AC2"]), (played["calls"][-1], ["AC1", "AC2", "AC3"])):
            self.assertEqual(re.findall(r"^- (AC\d+): ", call["brief"], re.M), found)
        self.assertEqual(self.status("PASS")["done"], ["T1", "T2"])
        resumed = json.loads(subprocess.check_output(command, cwd=self.repo))
        self.assertEqual([c["label"] for c in resumed["calls"]], ["start"])
        self.assertTrue(resumed["result"]["ok"])

    def legacy(self, suite=build.OK):
        old_plan = build.plan(build.block("T1"), header=f"Goal: Add one\nSuite: {suite}")
        self.assertEqual(self.start(old_plan)[0], 0)
        self.write("src/t1.py", "x = 1\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        self.head = self.cli("package", self.run)[1]["head"]
        self.review()
        return old_plan

    def test_design_plan_build_retry_resume_and_evidence(self):
        self.run.mkdir(parents=True)
        spec = self.run / "spec.md"
        spec.write_bytes(SPEC.read_bytes())
        code, out = self.start(PLAN)
        self.assertEqual((code, [t["id"] for t in out["tasks"]]), (0, ["T1", "T2"]), out)
        self.write("tests/test_export.py", TEST_EXPORT)
        self.write("export.py", "def export(rows): return ''\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 1)
        (self.run / "logs/T1-debug.md").write_text("Missing header", encoding="utf-8")
        self.write("export.py", EXPORT)
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        resumed = self.start(PLAN)[1]
        self.assertEqual((resumed["done"], [t["id"] for t in resumed["tasks"]]), (["T1"], ["T2"]))
        self.write("tests/test_save.py", TEST_WRITE)
        self.write("save.py", WRITE)
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T2")[0], 0)
        self.assertFalse(self.start(PLAN)[1]["verified"])  # interrupted before review
        package = self.cli("package", self.run)[1]
        self.assertEqual(package["suite"]["exit"], 0, package)
        self.head = package["head"]
        self.status("INCOMPLETE")
        evidence = {"AC1": {"met": True, "evidence": "test_january"}, "AC2": {"met": True, "evidence": "test_empty"}}
        self.review(criteria=evidence)
        self.assertIn("AC3", " ".join(self.status("INCOMPLETE")["reasons"]))
        evidence["AC3"] = {"met": False, "evidence": "test_missing is too weak"}
        self.review(criteria=evidence)
        self.status("FAIL")
        evidence["AC3"] = {"met": True, "evidence": "test_missing"}
        self.review(criteria=evidence)
        final = self.status("PASS")
        self.assertEqual(final["criteria"], {"met": ["AC1", "AC2", "AC3"], "total": 3})
        self.assertIn("Missing header", (self.run / "debug.md").read_text(encoding="utf-8"))
        self.assertTrue(self.start(PLAN)[1]["verified"])
        self.assertEqual(len(self.ledger()), 3)
        spec.write_bytes(SPEC.read_bytes() + b"\nNew condition\n")
        self.assertEqual(self.status("INCOMPLETE")["done"], [])
        self.assertEqual(self.start(PLAN)[0], 2)
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T2")[0], 2)
        self.assertEqual(self.cli("package", self.run)[0], 2)

    def test_old_plan_new_run_and_changed_plan(self):
        plan = self.legacy()
        self.status("PASS")
        self.assertEqual(self.start(plan.replace("Add one", "Other work"))[0], 2)
        self.status("INCOMPLETE")

    def test_stale_and_invalid_records_and_high_finding(self):
        self.legacy()
        self.review(head="old")
        self.assertEqual(self.status("INCOMPLETE")["review"], "stale")
        self.review(findings=[{"severity": "low"}])
        self.assertEqual(self.status("INCOMPLETE")["review"], "invalid")
        self.review(findings=[{"file": "src/t1.py", "line": 1, "severity": "high",
                               "claim": "value should be 2", "evidence": "x = 1"}])
        self.status("FAIL")
        self.review()
        self.write("extra.py", "x = 2\n")
        self.status("INCOMPLETE")
        build.git(self.repo, "add", "extra.py")
        build.git(self.repo, "commit", "-q", "-m", "later commit")
        out = self.status("INCOMPLETE")
        self.assertEqual((out["suite"], out["review"]), ("stale", "stale"))
        self.head = self.cli("package", self.run)[1]["head"]
        self.status("INCOMPLETE")
        self.review()
        self.status("PASS")
        (self.run / "suite.json").write_text("{", encoding="utf-8")
        self.status("INCOMPLETE")

    def test_pre_suite_dirty_even_if_test_cleans_up(self):
        marker = self.repo / "scratch.txt"
        marker_cmd = 'python -c "from pathlib import Path; Path(\'scratch.txt\').unlink(missing_ok=True)"'
        self.legacy(marker_cmd)
        self.write("scratch.txt", "test input")
        suite = self.cli("package", self.run)[1]["suite"]
        self.assertFalse(marker.exists())
        self.assertEqual((suite["before"], suite["uncommitted"]), (["scratch.txt"], []))
        self.review()
        self.status("INCOMPLETE")

    def test_empty_suite_blocks_delivery(self):
        self.legacy("python -m unittest discover")
        self.status("INCOMPLETE")

    def test_blocked_fixer_cannot_commit_partial_changes(self):
        self.start()
        self.write("src/t1.py", "x = 1\n")
        for _ in range(2):
            code, out = self.cli("gate", self.run, "--tasks", "T1", "--blocked", "T1")
            self.assertEqual((code, out["failed"]), (1, ["T1"]))
        self.assertEqual(self.status("FAIL")["parked"], ["T1"])
        self.assertEqual(build.git(self.repo, "rev-list", "--count", "HEAD"), "1")

    def test_resume_keeps_parked_tasks_and_refuses_their_dependents(self):
        self.start()
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T3")[0], 2)
        self.cli("gate", self.run, "--tasks", "T1", "--blocked", "T1")
        self.assertEqual(self.start()[1]["retrying"], ["T1"])
        self.cli("gate", self.run, "--tasks", "T1", "--blocked", "T1")
        resume = self.start()[1]
        self.assertEqual(resume["parked"], ["T1"])
        self.assertEqual([t["id"] for t in resume["tasks"]], ["T2", "T3"])
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T3")[0], 2)


if __name__ == "__main__":
    unittest.main()
