"""Offline tests for skills/build/scripts/vafer_build.py, run on temporary git repositories."""

from __future__ import annotations

import ast
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_DIR = REPOSITORY / "skills" / "build"
SCRIPT = SKILL_DIR / "scripts" / "vafer_build.py"
sys.path.insert(0, str(SCRIPT.parent))
import vafer_build as vb  # noqa: E402

OK = 'python -c "pass"'
FAIL = "python -c \"print('çalıştı'); raise SystemExit(3)\""
MAX_SCRIPT_LINES = 430  # design cap 400, plus usage text; +9 in review: no-change gate, diff flags, uncommitted
# +6: parse() tracks code fences so a task heading inside a fenced example stays Do text; +2: the open-fence flag
MAX_FORMAT_WORDS = 400
STDLIB = set(sys.stdlib_module_names) | {"__future__"}
EMPHATIC = re.compile(r"\b(MUST|NEVER|ALWAYS|IMPORTANT|CRITICAL|REQUIRED)\b")
_saved_env = {}


def setUpModule():
    """Keep the developer's global and system git config (identity, hooks, autocrlf) out of the tests."""
    empty = Path(tempfile.mkdtemp(prefix="vafer-gitcfg-")) / "gitconfig"
    empty.write_text("", encoding="utf-8")
    for key, value in (("GIT_CONFIG_GLOBAL", str(empty)), ("GIT_CONFIG_NOSYSTEM", "1")):
        _saved_env[key] = os.environ.get(key)
        os.environ[key] = value


def tearDownModule():
    for key, value in _saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def block(tid, title="Step", files=None, needs="none", consumes=None, produces=None, run=OK, effort=None,
          do="Write it.", proof="exempt: fixture command"):
    fields = [("Files", files if files is not None else f"src/{tid.lower()}.py"), ("Needs", needs),
              ("Consumes", consumes), ("Produces", produces), ("Run", run), ("Proof", proof),
              ("Effort", effort), ("Do", do)]
    return "\n".join([f"## {tid}: {title}"] + [f"{k}: {v}" for k, v in fields if v is not None])


def plan(*blocks, header=f"Goal: Add a greeting.\nSuite: {OK}"):
    return "# Plan: greet\n\n" + header + "\n\n" + "\n\n".join(blocks) + "\n"


THREE = plan(block("T1", "Write greet", produces="greet"), block("T2", "Write docs", files="docs/greet guide.md"),
             block("T3", "Use greet", needs="T1", consumes="greet", effort="high", do="Call greet().\nKeep it short."))


def git(repo, *args):
    out = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8")
    if out.returncode:
        raise AssertionError(f"git {args}: {out.stderr}")
    return out.stdout.strip()


def link_dir(link, target):
    """A folder link that needs no special rights: a junction on Windows, a symlink elsewhere."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def unlink_dir(link):
    (os.rmdir if os.name == "nt" else os.unlink)(link)  # the link alone, never what it points at


def aliases(case, folder):
    """Other spellings of an existing folder: through a link and, where the drive has one, its 8.3 short name."""
    base = Path(tempfile.mkdtemp(prefix="vafer-alias-"))
    case.addCleanup(shutil.rmtree, base, ignore_errors=True)
    link_dir(base / "link", folder)
    case.addCleanup(unlink_dir, base / "link")  # cleanups run last in, first out
    found = {"link": base / "link"}
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.windll.kernel32.GetShortPathNameW(str(folder.resolve()), buf, len(buf))
        if size and Path(buf.value) != folder.resolve():
            found["short name"] = Path(buf.value)
    return found


class LintTest(unittest.TestCase):
    def kinds(self, text):
        return [f["kind"] for f in vb.lint_text(text)["flags"]]

    def test_valid_plan_parses_to_tasks_and_waves(self):
        result = vb.lint_text(THREE)
        self.assertEqual(result["flags"], [])
        self.assertEqual([t["id"] for t in result["tasks"]], ["T1", "T2", "T3"])
        self.assertEqual(result["waves"], [["T1", "T2"], ["T3"]])
        t2, t3 = result["tasks"][1], result["tasks"][2]
        self.assertEqual(t2["files"], ["docs/greet guide.md"])
        self.assertEqual((t3["needs"], t3["consumes"], t3["effort"]), (["T1"], ["greet"], "high"))
        self.assertEqual(t3["do"], "Call greet().\nKeep it short.")
        self.assertEqual((result["goal"], result["suite"]), ("Add a greeting.", OK))
        self.assertEqual(result["est_agents"], 3 + 3 + 2)  # one writer and one gate per task, start and review

    def test_a_task_heading_inside_a_code_fence_is_do_text(self):
        inner = "Show an example:\n```markdown\n## T2: inner\nRun: python -m bad\n```\n~~~\n## T9: tilde\n~~~\nDone."
        result = vb.lint_text(plan(block("T1", do=inner), block("T2", files="src/b.py")))
        self.assertEqual(result["flags"], [])
        self.assertEqual([t["id"] for t in result["tasks"]], ["T1", "T2"])
        t1 = result["tasks"][0]
        self.assertEqual((t1["run"], t1["title"]), (OK, "Step"))
        self.assertEqual(t1["do"], inner)

    def test_a_fence_left_open_is_flagged_not_silently_swallowing_tasks(self):
        result = vb.lint_text(plan(block("T1", do="Show an example:\n```python\nprint('hi')"), block("T2", files="src/b.py")))
        self.assertEqual([t["id"] for t in result["tasks"]], ["T1"])  # T2 is read as T1's Do text
        self.assertEqual([(f["kind"], f["task"]) for f in result["flags"]], [("open-fence", "T1")])
        self.assertFalse(result["ok"])
        self.assertEqual(set(result["flags"][0]), {"kind", "task", "detail"})

    def test_each_defect_raises_one_named_flag(self):
        cases = {
            "missing-field": plan(block("T1", run=None)),
            "unknown-need": plan(block("T1", needs="T9")),
            "later-need": plan(block("T1", needs="T2"), block("T2")),
            "duplicate-id": plan(block("T1"), block("T1", files="src/b.py")),
            "unproduced": plan(block("T1", consumes="greet")),
            "placeholder": plan(block("T1", do="TBD")),
            "bad-path": plan(block("T1", files="C:/elsewhere/a.py")),
            "bad-effort": plan(block("T1", effort="max")),
            "bad-proof": plan(block("T1", proof="skip")),
            "missing-header": plan(block("T1"), header="Goal: x"),
        }
        for kind, text in cases.items():
            with self.subTest(kind):
                self.assertEqual(self.kinds(text), [kind])
        for text in (plan(block("T1", needs="T2"), block("T2", needs="T1")),  # a cycle always has a later need
                     plan(block("T1", files="../out.py")), plan(block("T1", files="src/*.py"))):
            self.assertEqual(len(self.kinds(text)), 1, text)

    def test_consumes_must_come_from_a_needed_task(self):
        sibling = plan(block("T1", produces="greet"), block("T2", consumes="greet"))
        self.assertEqual(self.kinds(sibling), ["unproduced"])
        chain = plan(block("T1", produces="greet"), block("T2", needs="T1"), block("T3", needs="T2", consumes="greet"))
        self.assertEqual(self.kinds(chain), [])

    def test_shared_files_and_width_split_waves(self):
        shared = vb.lint_text(plan(block("T1", files="src/a.py"), block("T2", files="src/a.py, src/b.py"), block("T3")))
        self.assertEqual(shared["waves"], [["T1", "T3"], ["T2"]])
        seven = vb.lint_text(plan(*(block(f"T{i}") for i in range(1, 8))))
        self.assertEqual([len(w) for w in seven["waves"]], [6, 1])
        self.assertEqual(seven["est_agents"], 7 + 7 + 2)
        self.assertEqual(len(vb.lint_text(plan(*(block(f"T{i}") for i in range(1, 8))), width=3)["waves"]), 3)
        many = plan(*(block(f"T{i}") for i in range(1, 14)))
        self.assertEqual(self.kinds(many), ["too-many-tasks"])

    def test_signatures_are_indivisible(self):
        first = 'first(x: int, y: int) -> dict[str, tuple[int, int]]'
        second = 'second(x: int, z: str = "a,b") -> Map<String, List<int>>'
        tasks = [block("T1", produces=first + ", " + second),
                 block("T2", needs="T1", consumes=second + "; " + first)]
        lint = vb.lint_text(plan(*tasks))
        self.assertEqual(lint["flags"], [])
        self.assertEqual(lint["tasks"][0]["produces"], [first, second])
        self.assertEqual(lint["tasks"][1]["consumes"], [second, first])
        wrong = block("T2", needs="T1", consumes=second.replace("second(", "first("))
        self.assertEqual(self.kinds(plan(tasks[0], wrong)), ["unproduced"])

    def test_spec_coverage(self):
        text = plan(block("T1")).replace("Do:", "Covers: AC1, AC2\nDo:")
        spec = "## Acceptance\n- AC1: An input.\n- AC2: An output.\n```\nAC3: example only\n```"
        lint = vb.lint_text(text, spec_text=spec)
        self.assertEqual(lint["criteria"], ["AC1", "AC2"])
        self.assertEqual(lint["tasks"][0]["covers"], lint["criteria"])
        self.assertTrue(lint["ok"])
        for changed, expected in ((text.replace("AC2", "AC3"), ["unknown-criterion", "uncovered"]),
                                  (plan(block("T1")), ["uncovered", "uncovered"])):
            self.assertEqual([f["kind"] for f in vb.lint_text(changed, spec_text=spec)["flags"]], expected)
        self.assertFalse(vb.lint_text(text, spec_text=spec + "\nAC1: Other")["ok"])
        self.assertTrue(vb.lint_text(THREE, spec_text="Old requirements without ids.")["ok"])


class RepoCase(unittest.TestCase):
    """A throwaway git repository on main with one commit, in a path with a space and non-ASCII letters."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer bü "))
        self.repo = self.tmp / "repo ş"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "VAFER Test")
        git(self.repo, "config", "user.email", "test@example.invalid")
        self.write("README.md", "hello\n")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "init")
        self.run = self.repo / ".vafer" / "build" / "2026-12-04-greet"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = vb.main([str(a) for a in args])
        return code, json.loads(buf.getvalue())

    def start(self, text=THREE):
        self.run.mkdir(parents=True, exist_ok=True)
        (self.run / "plan.md").write_text(text, encoding="utf-8")
        return self.cli("start", self.run, self.run / "plan.md", self.repo)

    def ledger(self):
        return [json.loads(line) for line in (self.run / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]

    def committed(self, rev="HEAD"):
        return git(self.repo, "show", "--name-only", "--format=", rev).splitlines()


class StartTest(RepoCase):
    def test_start_resolves_spec_and_refuses_gaps(self):
        text = plan(block("T1"), header=f"Goal: x\nSuite: {OK}\nSpec: spec.md")
        self.assertEqual(self.start(text)[1]["flags"][0]["kind"], "missing-spec")
        (self.run / "spec.md").write_text("- AC1: Works.\n", encoding="utf-8")
        self.assertEqual(self.start(text)[1]["flags"][0]["kind"], "uncovered")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertTrue(self.start(text.replace("Do:", "Covers: AC1\nDo:"))[1]["ok"])

    def test_dirty_tree_is_refused(self):
        self.write("README.md", "changed\n")
        code, out = self.start()
        self.assertEqual((code, out["ok"]), (2, False))
        self.assertIn("README.md", out["error"])
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")

    def test_start_on_main_creates_branch_and_records_base(self):
        head = git(self.repo, "rev-parse", "HEAD")
        code, out = self.start()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["branch"], "vafer-build/2026-12-04-greet")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "vafer-build/2026-12-04-greet")
        self.assertEqual(json.loads((self.run / "run.json").read_text(encoding="utf-8"))["base"], head)
        self.assertEqual(out["waves"], [["T1", "T2"], ["T3"]])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")  # the run folder is git-ignored

    def test_lint_flags_stop_start(self):
        code, out = self.start(plan(block("T1", do="TODO")))
        self.assertEqual((code, out["ok"]), (1, False))
        self.assertEqual([f["kind"] for f in out["flags"]], ["placeholder"])
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")

    def test_resume_skips_passed_tasks_whose_commit_is_still_in_history(self):
        self.start()
        self.write("src/t1.py", "x = 1\n")
        self.cli("gate", self.run, "--tasks", "T1")
        code, out = self.start()
        self.assertEqual((code, out["done"]), (0, ["T1"]))
        self.assertEqual(out["waves"], [["T2", "T3"]])
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        code, out = self.start()
        self.assertEqual((code, out["done"]), (0, []))
        self.assertEqual(out["waves"], [["T1", "T2"], ["T3"]])

    def test_untracked_bytecode_does_not_block_start_but_a_tracked_pyc_does(self):
        self.write("pkg/__pycache__/x.pyc", "cache\n")
        self.write("pkg/y.pyc", "cache\n")
        code, out = self.start()
        self.assertEqual(code, 0, out)
        git(self.repo, "add", "-f", "pkg/y.pyc")
        git(self.repo, "commit", "-q", "-m", "tracked pyc")
        self.write("pkg/y.pyc", "changed\n")
        code, out = self.start()
        self.assertEqual(code, 2)
        self.assertIn("pkg/y.pyc", out["error"])

    def test_resume_on_another_branch_is_refused(self):
        self.start()
        git(self.repo, "switch", "-q", "main")
        code, out = self.start()
        self.assertEqual(code, 2)
        self.assertIn("vafer-build/2026-12-04-greet", out["error"])


class GateTest(RepoCase):
    def test_refuses_stray_before_testing_then_commits_only_declared_files(self):
        self.start()
        self.write("src/t1.py", "x = 1\n")
        self.write("stray.txt", "not declared\n")
        self.write("staged.txt", "staged by an implementer\n")
        git(self.repo, "add", "staged.txt")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(code, 2, out)
        for path in ("staged.txt", "stray.txt"):
            self.assertIn(path, out["error"])
        self.assertFalse((self.run / "ledger.jsonl").exists())
        git(self.repo, "restore", "--staged", "staged.txt")
        (self.repo / "staged.txt").unlink()
        (self.repo / "stray.txt").unlink()
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.committed(), ["src/t1.py"])
        self.assertEqual(git(self.repo, "log", "-1", "--format=%s"), "T1: Write greet")
        self.assertEqual(out["stray"], [])
        line = self.ledger()[-1]
        self.assertEqual((line["task"], line["status"], line["exit"]), ("T1", "pass", 0))
        self.assertEqual(line["commit"], git(self.repo, "rev-parse", "HEAD"))

    def test_fail_records_log_tail_and_makes_no_commit(self):
        self.start(plan(block("T1", run=FAIL), block("T2")))
        head = git(self.repo, "rev-parse", "HEAD")
        self.write("src/t1.py", "x = 1\n")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(code, 1)
        self.assertEqual((out["failed"], out["passed"]), (["T1"], []))
        t1 = out["results"][0]
        self.assertEqual((t1["status"], t1["exit"], t1["commit"]), ("fail", 3, None))
        self.assertIn("çalıştı", t1["tail"])
        self.assertIn("çalıştı", (self.run / "logs" / "T1.log").read_text(encoding="utf-8"))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)
        self.assertIn("src/t1.py", git(self.repo, "status", "--porcelain", "-uall"))

    def test_timeout_and_failing_commit_hook_are_fails(self):
        self.start(plan(block("T1", run='python -c "import time; time.sleep(30)"'), block("T2")))
        hook = self.repo / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho hook says no\nexit 1\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        head = git(self.repo, "rev-parse", "HEAD")
        code, out = self.cli("gate", self.run, "--tasks", "T1", "--timeout", "2")
        self.assertEqual((code, out["failed"]), (1, ["T1"]))
        self.assertEqual(out["results"][0]["reason"], "timeout")
        self.assertLess(out["results"][0]["seconds"], 20)
        self.write("src/t2.py", "y = 2\n")
        code, out = self.cli("gate", self.run, "--tasks", "T2")
        self.assertEqual((code, out["failed"]), (1, ["T2"]))
        self.assertEqual(out["results"][0]["reason"], "git add or commit failed; see the log")
        self.assertIn("hook says no", out["results"][0]["tail"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_a_pass_that_changed_no_declared_file_is_a_fail(self):
        self.start(plan(block("T1"), block("T2")))
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual((code, out["failed"], out["passed"]), (1, ["T1"], []))
        self.assertIn("no declared file changed", out["results"][0]["reason"])
        self.write("src/t2.py", "y = 2\n")
        code, out = self.cli("gate", self.run, "--tasks", "T2")
        commit = out["results"][0]["commit"]
        code, out = self.cli("gate", self.run, "--tasks", "T2")  # a rerun after a lost gate report keeps the pass
        self.assertEqual((code, out["results"][0]["commit"]), (0, commit))

    def test_run_skips_bytecode_and_untracked_cache_is_not_stray(self):
        run = "python -c \"import os,sys; sys.exit(0 if os.environ.get('PYTHONDONTWRITEBYTECODE') == '1' else 5)\""
        self.start(plan(block("T1", run=run), block("T2")))
        self.write("src/t1.py", "x = 1\n")
        self.write("pkg/__pycache__/x.pyc", "cache\n")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual((code, out["passed"]), (0, ["T1"]), out)
        self.assertEqual(out["stray"], [])

    def test_gate_refuses_on_another_branch_and_unknown_task(self):
        self.start()
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T9")[0], 2)
        git(self.repo, "switch", "-q", "main")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(code, 2)
        self.assertFalse((self.run / "ledger.jsonl").exists())


class PackageStatusTest(RepoCase):
    def build_one(self, text=None):
        self.start(text or plan(block("T1", files="src/greet.py"), block("T2")))
        self.write("src/greet.py", "def greet():\n    return 'hi'\n\n\nprint(greet())\n")
        self.cli("gate", self.run, "--tasks", "T1")

    def test_package_writes_diff_and_runs_suite(self):
        self.build_one()
        code, out = self.cli("package", self.run)
        self.assertEqual(code, 0, out)
        patch = (self.run / "diff.patch").read_text(encoding="utf-8")
        self.assertIn("+++ b/src/greet.py", patch)
        self.assertEqual((out["suite"]["exit"], out["commits"]), (0, 1))
        self.assertTrue((self.run / "logs" / "suite.log").is_file())

    def test_package_refuses_empty_range_and_foreign_head(self):
        self.write("other.txt", "x\n")
        git(self.repo, "add", "other.txt")
        git(self.repo, "commit", "-q", "-m", "other")
        self.start()
        self.assertEqual(self.cli("package", self.run)[0], 2)  # base == HEAD
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")  # HEAD is now behind base
        self.assertEqual(self.cli("package", self.run)[0], 2)

    def test_status_rebuilds_from_ledger_and_git(self):
        self.build_one(plan(block("T1", files="src/greet.py"), block("T2", run=FAIL), block("T3", needs="T2")))
        self.cli("gate", self.run, "--tasks", "T2")
        self.cli("gate", self.run, "--tasks", "T2")  # second failure parks T2; T3 never ran
        (self.run / "agent.json").write_text('{"done": ["T1", "T2", "T3"]}', encoding="utf-8")
        self.cli("package", self.run)
        finding = {"file": "src/greet.py", "line": 2, "severity": "low", "claim": "a", "evidence": "e"}
        review = {"findings": [finding, dict(finding, severity="high", claim="b"),
                               dict(finding, line=400), dict(finding, file="README.md", line=1)], "declined": []}
        (self.run / "review.json").write_text(json.dumps(review), encoding="utf-8")
        code, out = self.cli("status", self.run)
        self.assertEqual((code, out["ok"], out["result"]), (1, False, "FAIL"), out)
        self.assertEqual((out["done"], out["parked"], out["skipped"]), (["T1"], ["T2"], ["T3"]))
        self.assertEqual(len(out["findings"]), 1)
        self.assertEqual((out["findings"][0]["severity"], out["dropped"]), ("high", 2))
        self.assertIn("1/3", out["line"])

    def test_status_holds_up_to_repo_diff_config_a_dirty_suite_and_a_malformed_review(self):
        git(self.repo, "config", "diff.noprefix", "true")
        git(self.repo, "config", "color.ui", "always")
        self.build_one()
        self.write("helper.py", "x = 1\n")  # the suite can pass on a file the branch does not hold
        out = self.cli("package", self.run)[1]
        self.assertEqual(out["suite"]["uncommitted"], ["helper.py"])
        self.assertNotIn("\x1b", (self.run / "diff.patch").read_text(encoding="utf-8"))
        finding = {"file": "src/greet.py", "line": 2, "severity": "low", "claim": "a", "evidence": "e"}
        (self.run / "review.json").write_text(json.dumps({"findings": [finding]}), encoding="utf-8")
        out = self.cli("status", self.run)[1]
        self.assertEqual((len(out["findings"]), out["dropped"]), (1, 0))
        self.assertIn("suite pass (1 uncommitted file in the tree)", out["line"])
        for bad in ("[]", '{"findings": "none"}', '{"findings": ["src/greet.py:2 x"]}'):
            (self.run / "review.json").write_text(bad, encoding="utf-8")
            code, out = self.cli("status", self.run)
            self.assertEqual((code, out["findings"], out["result"]), (1, [], "INCOMPLETE"), bad)

    def test_no_work_is_not_a_pass(self):
        self.start()
        code, out = self.cli("status", self.run)
        self.assertEqual((code, out["ok"], out["result"]), (1, False, "INCOMPLETE"))
        self.assertEqual(out["done"], [])
        self.assertEqual(json.loads((self.run / "verify.json").read_text(encoding="utf-8")), out)

    def test_status_counts_a_reset_commit_as_not_done_and_a_failed_suite_exits_1(self):
        self.build_one(plan(block("T1", files="src/greet.py"), header=f"Goal: x\nSuite: {FAIL}"))
        out = self.cli("package", self.run)[1]
        self.assertEqual(out["suite"]["exit"], 3)
        self.assertEqual(self.cli("status", self.run)[0], 1)
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        self.assertEqual(self.cli("status", self.run)[1]["done"], [])


class CliTest(RepoCase):
    def test_cli_prints_one_utf8_json_object(self):
        (self.tmp / "plan ü.md").write_text(plan(block("T1", "Selamlama ğ")), encoding="utf-8")
        out = subprocess.run([sys.executable, str(SCRIPT), "lint", str(self.tmp / "plan ü.md")], capture_output=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout.decode("utf-8"))["tasks"][0]["title"], "Selamlama ğ")
        missing = subprocess.run([sys.executable, str(SCRIPT), "lint", str(self.tmp / "none.md")], capture_output=True)
        self.assertEqual((missing.returncode, json.loads(missing.stdout)["ok"]), (2, False))


class HygieneTest(unittest.TestCase):
    def test_script_size_and_stdlib_only(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), MAX_SCRIPT_LINES)
        names = set()
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add(node.module.split(".")[0])
        self.assertEqual(names - STDLIB, {"vafer_card", "vafer_delivery", "vafer_plan", "vafer_proof", "vafer_verify", "vafer_workspace"})
        proof = SCRIPT.with_name("vafer_proof.py")
        for module in (SCRIPT.with_name("vafer_card.py"), SCRIPT.with_name("vafer_plan.py"), SCRIPT.with_name("vafer_delivery.py"), proof, *list((REPOSITORY / "skills/verify/scripts").glob("*.py"))):
            tree = ast.parse(module.read_text(encoding="utf-8"))
            own = {"vafer_delivery", "vafer_plan", "vafer_verify"} if module == proof else set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module.split(".")[0], STDLIB | {"vafer_workspace"} | own)
                if isinstance(node, ast.Import):
                    self.assertTrue(all(a.name.split(".")[0] in STDLIB for a in node.names))
        for word in ('"--no-verify"', '"push"', '"--force"', '"-f"'):  # git arguments the script never passes
            self.assertNotIn(word, text + proof.read_text(encoding="utf-8"))
        for word in ('"checkout"', '"stash"', '"reset"'):  # they would touch the index
            self.assertNotIn(word, proof.read_text(encoding="utf-8"))

    def test_plan_format_is_short_and_plain(self):
        text = (SKILL_DIR / "references" / "plan-format.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.split()), MAX_FORMAT_WORDS)
        self.assertIsNone(EMPHATIC.search(text))
        example = re.search(r"```\w*\n(.*?)```", text, re.S).group(1)
        self.assertEqual(vb.lint_text(example)["flags"], [])


WORKFLOW = SKILL_DIR / "workflows" / "build.js"
HARNESS = REPOSITORY / "tests" / "build_harness.js"
MAX_WORKFLOW_LINES = 250
MAX_SKILL_WORDS = 600
MAX_DESCRIPTION_CHARS = 450
ALLOWED_FRONTMATTER = {"name", "description", "license", "compatibility", "metadata"}
ARGS = {"plan": "C:\\r\\run\\plan.md", "repo": "C:/r", "run": "C:/r/run/", "script": "C:/s/vafer_build.py"}
START = {**vb.lint_text(THREE, width=1), "run": "C:/r/run", "repo": "C:/r", "branch": "vafer-build/run", "created_branch": True,
         "base": "b4se", "done": []}


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WorkflowTest(unittest.TestCase):
    def play(self, **scenario):
        scenario.setdefault("args", ARGS)
        scenario.setdefault("start", START)
        out = subprocess.run(["node", str(HARNESS), str(WORKFLOW), json.dumps(scenario)], capture_output=True,
                             text=True, encoding="utf-8", check=True)
        return json.loads(out.stdout)

    def labels(self, played):
        return [c["label"] for c in played["calls"]]

    def test_all_pass_runs_one_agent_per_stage_with_explicit_efforts(self):
        played = self.play()
        self.assertEqual(self.labels(played), ["start", "impl:T1", "gate:T1", "impl:T2", "gate:T2", "impl:T3", "gate:T3", "review"])
        efforts = {c["label"]: c["effort"] for c in played["calls"]}
        self.assertEqual(efforts, {"start": "low", "impl:T1": "medium", "impl:T2": "medium", "gate:T1": "low", "gate:T2": "low",
                                   "impl:T3": "high", "gate:T3": "low", "review": "high"})
        result = played["result"]
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["agents"], START["est_agents"])  # the count announced before launch
        self.assertEqual((result["done"], result["parked"], result["skipped"]), (["T1", "T2", "T3"], [], []))
        self.assertEqual(len(result["rulings"]), 3)
        self.assertEqual(result["status"], 'python "C:/s/vafer_build.py" status "C:/r/run"')
        self.assertTrue(all(c.get("model") is None for c in played["calls"]))

    def test_briefs_carry_the_script_commands(self):
        calls = {c["label"]: c["prompt"] for c in self.play()["calls"]}
        self.assertIn('python "C:/s/vafer_build.py" start "C:/r/run" "C:/r/run/plan.md" "C:/r" --width 1', calls["start"])
        self.assertIn('python "C:/s/vafer_build.py" gate "C:/r/run" --tasks T1', calls["gate:T1"])
        impl = calls["impl:T2"]
        for part in ("docs/greet guide.md", OK, "Do not commit", "Do not create worktrees"):
            self.assertIn(part, impl)
        self.assertIn("assert the new behaviour itself", impl)
        for part in ("proof.weak", "proof.exempt", '"proof":{}'):
            self.assertIn(part, calls["review"])
        self.assertNotIn("red.log", " ".join(calls.values()))  # the gate writes the failing evidence
        self.assertIn("greet", calls["impl:T3"])  # Consumes reaches the brief
        self.assertIn('python "C:/s/vafer_build.py" package "C:/r/run"', calls["review"])
        self.assertIn("C:/r/run/review.json", calls["review"])

    def test_failed_gate_gets_one_fixer_then_a_regate(self):
        played = self.play(gateFails={"T1": 1}, stray=["src/t1.py", "notes.txt"])
        self.assertEqual(played["result"]["stray"], ["notes.txt"])  # a declared file is not stray
        self.assertEqual(self.labels(played), ["start", "impl:T1", "gate:T1", "fix:T1", "regate:T1", "impl:T2", "gate:T2",
                                               "impl:T3", "gate:T3", "review"])
        calls = {c["label"]: c for c in played["calls"]}
        self.assertEqual((calls["fix:T1"]["effort"], calls["regate:T1"]["effort"]), ("high", "low"))
        self.assertIn("--tasks T1", calls["regate:T1"]["prompt"])
        self.assertIn("run/logs/T1.log", calls["fix:T1"]["prompt"])
        self.assertEqual(played["result"]["done"], ["T1", "T2", "T3"])

    def test_a_second_fail_parks_the_task_and_skips_its_dependents(self):
        played = self.play(gateFails={"T1": 2})
        self.assertEqual(self.labels(played), ["start", "impl:T1", "gate:T1", "fix:T1", "regate:T1", "impl:T2", "gate:T2", "review"])
        result = played["result"]
        self.assertEqual((result["done"], result["parked"], result["skipped"]), (["T2"], ["T1"], ["T3"]))
        self.assertFalse(result["ok"])
        self.assertTrue(result["workflow_ok"])
        self.assertEqual(result["result"], "FAIL")
        shared = vb.lint_text(plan(block("T1", files="src/a.py"), block("T2", files="src/a.py, src/b.py")))
        played = self.play(start={**START, **shared}, gateFails={"T1": 2})  # T2 would commit T1's half-done edits
        self.assertNotIn("impl:T2", self.labels(played))
        self.assertEqual((played["result"]["parked"], played["result"]["skipped"]), (["T1"], ["T2"]))

    def test_an_implementer_that_fails_goes_straight_to_the_fixer(self):
        for scenario in ({"fail": ["impl:T2"]}, {"blocked": ["impl:T2"]}):
            played = self.play(**scenario)
            gate = next(c["prompt"] for c in played["calls"] if c["label"] == "gate:T2")
            self.assertIn("--tasks T2 --blocked T2\n", gate)
            self.assertEqual(self.labels(played)[5:7], ["fix:T2", "regate:T2"], scenario)
            self.assertEqual(played["result"]["done"], ["T1", "T2", "T3"])

    def test_start_problems_stop_the_run_before_any_implementer(self):
        flagged = self.play(start={**START, "ok": False, "flags": [{"kind": "placeholder", "task": "T1", "detail": "x"}]})
        self.assertEqual((self.labels(flagged), flagged["result"]["ok"]), (["start"], False))
        self.assertEqual(flagged["result"]["flags"][0]["kind"], "placeholder")
        self.assertFalse(self.play(start=None)["result"]["ok"])
        refused = self.play(start={"ok": False, "error": "working tree has uncommitted changes"})
        self.assertIn("uncommitted", refused["result"]["error"])
        self.assertEqual(self.play(args={"plan": "p"})["result"]["ok"], False)

    def test_a_gate_refusal_stops_the_run_with_what_it_has(self):
        result = self.play(gateError="HEAD is not on vafer-build/run")["result"]
        self.assertFalse(result["ok"])
        self.assertIn("HEAD is not on", result["error"])
        self.assertEqual((result["branch"], result["done"]), ("vafer-build/run", []))

    def test_limits_and_review_switch_shrink_the_run(self):
        played = self.play(args={**ARGS, "limits": {"wave_width": 1, "tasks": 2}, "review": False})
        self.assertIn("--width 1", played["calls"][0]["prompt"])
        self.assertEqual(self.labels(played), ["start", "impl:T1", "gate:T1", "impl:T2", "gate:T2"])
        self.assertEqual((played["result"]["done"], played["result"]["dropped"]), (["T1", "T2"], ["T3"]))
        resumed = self.play(start={**START, "done": ["T1"], "tasks": START["tasks"][1:], "waves": [["T2", "T3"]]})
        self.assertEqual(self.labels(resumed), ["start", "impl:T2", "gate:T2", "impl:T3", "gate:T3", "review"])
        self.assertEqual(resumed["result"]["done"], ["T1", "T2", "T3"])
        self.assertFalse(played["result"]["ok"])
        last_gate = {**START, "done": ["T1", "T2", "T3"], "tasks": [], "waves": [], **vb.estimate(0, 0)}
        self.assertEqual(self.labels(self.play(start=last_gate)), ["start", "review"])
        finished = self.play(start={**last_gate, "verified": True})
        self.assertEqual(finished["result"]["agents"], vb.estimate(0, 0)["est_agents"])  # no review when nothing is left

    def test_delivery_depends_on_verification_and_review(self):
        for scenario in ({"review": {"verdict": "FAIL"}}, {"review": {"verdict": "INCOMPLETE"}},
                         {"review": {"suite_exit": 1}}, {"review": {"package_error": "missing"}},
                         {"fail": ["review"]}, {"args": {**ARGS, "review": False}}):
            self.assertFalse(self.play(**scenario)["result"]["ok"], scenario)
        played = self.play(gateFails={"T1": 1}, blocked=["fix:T1"])
        self.assertEqual(played["result"]["parked"], ["T1"])
        self.assertIn("vafer:debug", played["calls"][3]["prompt"])
        self.assertIn("--blocked T1", played["calls"][4]["prompt"])
        self.assertNotIn("impl:T3", self.labels(played))
        self.assertIn("status", played["calls"][-1]["prompt"])

    def test_resume_keeps_the_fix_limit_and_barriers(self):
        retry = self.play(start={**START, "retrying": ["T1"]}, gateFails={"T1": 1})
        self.assertEqual(self.labels(retry).count("fix:T1"), 1)
        self.assertNotIn("impl:T1", self.labels(retry))
        parked = self.play(start={**START, "parked": ["T1"], "waves": [["T2"], ["T3"]]})
        for played in (retry, parked):
            self.assertEqual(played["result"]["parked"], ["T1"])
            self.assertNotIn("impl:T3", self.labels(played))
            self.assertEqual(played["result"]["result"], "FAIL")


class SkillHygieneTest(unittest.TestCase):
    def split_skill(self):
        _, frontmatter, body = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
        return frontmatter, body

    def test_frontmatter(self):
        fields = {m[1]: m[2].strip() for m in re.finditer(r"^([A-Za-z][\w-]*):(.*)$", self.split_skill()[0], re.M)}
        self.assertLessEqual(set(fields), ALLOWED_FRONTMATTER)
        self.assertEqual(fields["name"], "build")
        self.assertLessEqual(len(fields["description"]), MAX_DESCRIPTION_CHARS)

    def test_skill_is_short_plain_and_names_real_files(self):
        body = self.split_skill()[1]
        self.assertLessEqual(len(body.split()), MAX_SKILL_WORDS)
        for path in (SKILL_DIR / "SKILL.md", WORKFLOW):
            self.assertEqual(EMPHATIC.findall(path.read_text(encoding="utf-8")), [], path.name)
        for rel in re.findall(r"\b((?:references|scripts|workflows)/[\w.-]+)", body):
            self.assertTrue((SKILL_DIR / rel).is_file(), rel)
        for part in ("workflows/build.js", "references/plan-format.md", "scripts/vafer_build.py", " lint ", " status ",
                     "resumeFromRunId"):
            self.assertIn(part, body)

    def test_workflow_budget(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertTrue(source.startswith("export const meta = {"))
        self.assertLessEqual(len(source.splitlines()), MAX_WORKFLOW_LINES)
        for banned in ("Date.now", "Math.random", "new Date()"):
            self.assertNotIn(banned, source)


if __name__ == "__main__":
    unittest.main()
