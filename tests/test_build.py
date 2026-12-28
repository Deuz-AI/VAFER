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

    def test_valid_plan_parses_to_full_tasks(self):
        result = vb.lint_text(THREE)
        self.assertEqual(result["flags"], [])
        self.assertEqual([t["id"] for t in result["tasks"]], ["T1", "T2", "T3"])
        self.assertNotIn("waves", result)
        t2, t3 = result["tasks"][1], result["tasks"][2]
        self.assertEqual(t2["files"], ["docs/greet guide.md"])
        self.assertEqual((t3["needs"], t3["consumes"], t3["effort"]), (["T1"], ["greet"], "high"))
        self.assertEqual(t3["do"], "Call greet().\nKeep it short.")
        self.assertEqual((result["goal"], result["suite"]), ("Add a greeting.", OK))
        self.assertEqual((result["est_agents"], result["est_minutes"]), (1, 26))  # the session builds, one agent reviews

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

    def test_a_file_that_git_ignores_is_flagged_where_the_repository_is_known(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, text = Path(tmp).resolve(), plan(block("T1", files="build/a.json, src/a.py"), block("T2", files="build/kept.json"))
            path = repo / "plan.md"
            look = lambda text: path.write_text(text, encoding="utf-8") and [  # noqa: E731
                (f["kind"], f["task"], f["detail"].partition(":")[0]) for f in vb.cmd_lint(path)[1]["flags"]]
            self.assertEqual(look(text), [])  # no repository
            git(repo, "init", "-q")
            for name in (".gitignore", "build/kept.json"):
                (repo / name).parent.mkdir(exist_ok=True)
                (repo / name).write_text("build/\n", encoding="utf-8")
                git(repo, "add", "-f", name)
            self.assertEqual(look(text), [("ignored-file", "T1", "build/a.json")])
            self.assertFalse(vb.cmd_lint(path)[1]["ok"])
            self.assertEqual(look(text.replace("src/a.py", "src/a.py, .gitignore")), [])

    def test_consumes_must_come_from_a_needed_task(self):
        sibling = plan(block("T1", produces="greet"), block("T2", consumes="greet"))
        self.assertEqual(self.kinds(sibling), ["unproduced"])
        chain = plan(block("T1", produces="greet"), block("T2", needs="T1"), block("T3", needs="T2", consumes="greet"))
        self.assertEqual(self.kinds(chain), [])

    def test_estimates_follow_effort_and_risk(self):
        estimates = lambda text: tuple(vb.lint_text(text)[k] for k in ("est_agents", "est_minutes"))  # noqa: E731
        seven = [block(f"T{i}") for i in range(1, 8)]
        self.assertEqual(estimates(plan(*seven)), (9, 10 + 7 * 3))
        seven[2] = block("T3", effort="low").replace("\nDo:", "\nRisk: high\nDo:")
        self.assertEqual(estimates(plan(*seven)), (10, 10 + 6 * 3 + 2))
        self.assertEqual(estimates(plan(block("T1", effort="high"))), (1, 20))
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

    def start(self, text=THREE, *options):
        self.run.mkdir(parents=True, exist_ok=True)
        (self.run / "plan.md").write_text(text, encoding="utf-8")
        return self.cli("start", self.run, self.run / "plan.md", self.repo, *options)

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

    def test_an_unknown_author_is_refused_before_anything_is_created(self):
        for key in ("user.name", "user.email"):
            git(self.repo, "config", "--unset", key)
        git(self.repo, "config", "user.useConfigOnly", "true")  # no guess from the name of the machine
        code, out = self.start()
        self.assertEqual((code, "user.name" in out["error"], "user.email" in out["error"]), (2, True, True), out)
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertFalse((self.run / "run.json").exists())

    def test_a_resume_goes_on_with_the_edits_of_the_next_task(self):
        text = plan(block("T1", files="src/a.py"), block("T2", files="src/b.py", needs="T1"), block("T3", files="src/A.py"),
                    block("T4", needs="T3"), block("T5", files="src/e.py, tests/test_e.py"), block("T6"))
        self.write("src/a.py", "x = 1\n")
        self.assertEqual(self.start(text)[0], 2)  # a new run takes over nothing
        (self.repo / "src/a.py").unlink()
        self.assertEqual(self.start(text)[1]["unfinished"], [])
        self.write("src/a.py", "x = 1\n")
        code, out = self.start(text)
        self.assertEqual((code, out.get("unfinished")), (0, ["src/a.py"]), out)
        for _ in range(2):
            self.cli("gate", self.run, "--blocked", "T1")
        self.write("tests/test_e.py", "x = 1\n")  # T2 and T4 wait for a parked task, T3 shares its file
        code, out = self.start(text)
        self.assertEqual((code, out.get("unfinished"), out.get("parked")), (0, ["tests/test_e.py"], ["T1"]), out)
        for other in ("src/t6.py", "notes.txt"):
            self.write(other, "mine\n")
            code, out = self.start(text)
            self.assertEqual((code, "uncommitted" in out["error"], other in out["error"]), (2, True, True), out)
            (self.repo / other).unlink()
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T5")[0], 0)
        self.write("src/e.py", "late\n")  # the task is done
        self.assertEqual(self.start(text)[0], 2)

    def test_start_on_main_creates_branch_and_records_base(self):
        head = git(self.repo, "rev-parse", "HEAD")
        code, out = self.start()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["branch"], "vafer-build/2026-12-04-greet")
        self.assertEqual(git(self.repo, "branch", "--show-current"), "vafer-build/2026-12-04-greet")
        self.assertEqual(json.loads((self.run / "run.json").read_text(encoding="utf-8"))["base"], head)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")  # the run folder is git-ignored

    def test_start_prints_what_is_left_without_the_do_text(self):
        text = plan(block("T1", "Write greet", effort="low"),
                    block("T2", "Use greet", needs="T1", effort="high", do="Call greet() once."),
                    block("T3", "Write docs", files="docs/greet guide.md, README.md").replace("\nDo:", "\nRisk: high\nDo:"))
        out = self.start(text)[1]
        tasks = [{"id": "T1", "title": "Write greet", "files": ["src/t1.py"], "needs": [], "risk": "normal", "effort": "low"},
                 {"id": "T2", "title": "Use greet", "files": ["src/t2.py"], "needs": ["T1"], "risk": "normal", "effort": "high"},
                 {"id": "T3", "title": "Write docs", "files": ["docs/greet guide.md", "README.md"], "needs": [],
                  "risk": "high", "effort": "medium"}]
        self.assertEqual((out["tasks"], out["held"]), (tasks, []))
        self.assertEqual((out["est_agents"], out["est_minutes"]), (2, 10 + 2 + 10 + 3))  # the review of T3 and of the branch
        self.assertNotIn("Call greet() once.", json.dumps(out))
        self.assertNotIn("waves", out)
        self.assertEqual(self.cli("lint", self.run / "plan.md")[1]["tasks"][1]["do"], "Call greet() once.")
        self.write("src/t1.py", "x = 1\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        out = self.start(text)[1]
        self.assertEqual((out["done"], out["tasks"]), (["T1"], tasks[1:]))
        self.assertEqual((out["est_agents"], out["est_minutes"]), (2, 10 + 10 + 3))
        for _ in range(2):
            self.cli("gate", self.run, "--blocked", "T3")
        out = self.start(text)[1]  # a parked task is not built again, and its files stay out of reach
        self.assertEqual((out["parked"], out["held"], out["tasks"]), (["T3"], tasks[2]["files"], tasks[1:2]))
        self.assertEqual((out["est_agents"], out["est_minutes"]), (1, 20))

    def test_estimate_when_nothing_is_left_to_build(self):
        text = plan(block("T1"))
        self.start(text)
        self.write("src/t1.py", "x = 1\n")
        self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(self.start(text)[1]["est_agents"], 1)  # cut off before the review
        head = self.cli("package", self.run)[1]["head"]
        (self.run / "review.json").write_text(json.dumps({"head": head, "findings": []}), encoding="utf-8")
        out = self.start(text)[1]
        self.assertEqual((out["verified"], out["tasks"], out["est_agents"]), (True, [], 0))

    def test_the_width_option_is_gone(self):
        self.start()
        for args in (("lint", self.run / "plan.md"), ("start", self.run, self.run / "plan.md", self.repo)):
            code, out = self.cli(*args, "--width", "1")
            self.assertEqual((code, "--width" in out["error"]), (2, True), out)

    def test_a_launcher_path_with_a_space_is_quoted_in_the_commands(self):
        launcher = self.tmp / "my python.exe"
        launcher.write_text("", encoding="utf-8")
        self.start()
        self.assertEqual(self.cli("start", self.run, self.run / "plan.md", self.repo, "--python", launcher.as_posix())[0], 0)
        state = json.loads((self.run / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(state["python"], f'"{launcher.as_posix()}"')

    def test_a_launcher_with_arguments_has_quotes_around_its_path_alone(self):
        folder = self.tmp / "my folder"
        folder.mkdir()
        for name in ("my", "my python.exe"):  # the longest path that exists is the launcher
            (folder / name).write_text("", encoding="utf-8")
        path = (folder / "my python.exe").as_posix()
        for rest in ("", " -X utf8", " python3", " python3 -u"):
            for given in (path, str(folder / "my python.exe")):
                with self.subTest(given + rest):
                    self.assertEqual(vb.launcher(given + rest), f'"{path}"{rest}')
        for given in ("/usr/bin/env python3", "py -3", "python"):
            with self.subTest(given):
                self.assertEqual(vb.launcher(given), given)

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
        self.assertEqual([t["id"] for t in out["tasks"]], ["T2", "T3"])
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        code, out = self.start()
        self.assertEqual((code, out["done"]), (0, []))
        self.assertEqual([t["id"] for t in out["tasks"]], ["T1", "T2", "T3"])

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
        self.assertLessEqual(len(SCRIPT.read_text(encoding="utf-8").splitlines()), MAX_SCRIPT_LINES)
        modules = [*SCRIPT.parent.glob("*.py"), *(REPOSITORY / "skills/verify/scripts").glob("*.py")]
        own = {module.stem for module in modules}
        self.assertLessEqual({"vafer_build", "vafer_gate", "vafer_proof", "vafer_run"}, own)
        for module in modules:
            text = module.read_text(encoding="utf-8")
            names = set()
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Import):
                    names |= {a.name.split(".")[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom):
                    names.add(node.module.split(".")[0])
            with self.subTest(module.name):
                self.assertLessEqual(names, STDLIB | own - {"vafer_build"})
                for word in ('"--no-verify"', '"push"', '"--force"', '"-f"',  # git arguments the scripts never pass
                             '"checkout"', '"stash"', '"reset"'):  # they would throw away or hide someone's edits
                    self.assertNotIn(word, text)

    def test_plan_format_is_short_and_plain(self):
        text = (SKILL_DIR / "references" / "plan-format.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.split()), MAX_FORMAT_WORDS)
        self.assertIsNone(EMPHATIC.search(text))
        example = re.search(r"```\w*\n(.*?)```", text, re.S).group(1)
        self.assertEqual(vb.lint_text(example)["flags"], [])


WORKFLOW = SKILL_DIR / "workflows" / "build.js"
HARNESS = REPOSITORY / "tests" / "build_harness.js"
ARGS = {"plan": "C:\\r\\run\\plan.md", "repo": "C:/r", "run": "C:/r/run/", "script": "C:/s/vafer_build.py"}
PRINTED = ("id", "title", "files", "needs", "risk", "effort")


def started(text, **more):
    """What start prints for a new run of this plan."""
    lint = vb.lint_text(text)
    return {**lint, "tasks": [{k: t[k] for k in PRINTED} for t in lint["tasks"]], "run": "C:/r/run", "repo": "C:/r",
            "branch": "vafer-build/run", "created_branch": True, "base": "b4se", "done": [], "parked": [], "held": [], **more}


START = started(THREE)
COMMAND = 'python "C:/s/vafer_build.py" '
SILENT = '--reason "the agent ended without a result"'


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

    def test_one_agent_per_task_plus_start_and_review(self):
        played = self.play()
        self.assertEqual(self.labels(played), ["start", "impl:T1", "impl:T2", "impl:T3", "review"])
        self.assertEqual([c["effort"] for c in played["calls"]], ["low", "medium", "medium", "high", "high"])
        result = played["result"]
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["agents"], 5)  # a workflow on request, although a session could build this plan
        self.assertEqual((result["done"], result["parked"], result["skipped"]), (["T1", "T2", "T3"], [], []))
        self.assertEqual(len(result["rulings"]), 3)
        self.assertEqual(result["status"], COMMAND + 'status "C:/r/run"')
        self.assertTrue(all(c.get("model") is None for c in played["calls"]))

    def test_seven_tasks_take_nine_agents_and_a_risky_one_a_tenth(self):
        seven = [block(f"T{i}", f"Step {i}") for i in range(1, 8)]
        plain = started(plan(*seven))
        seven[3] = seven[3].replace("\nDo:", "\nRisk: high\nDo:")
        for start, count in ((plain, 9), (started(plan(*seven)), 10)):
            played = self.play(start=start)
            self.assertEqual((played["result"]["ok"], played["result"]["agents"], start["est_agents"]), (True, count, count))
            self.assertEqual(len({c["display"] for c in played["calls"]}), count)
        self.assertEqual(self.labels(played)[4:7], ["impl:T4", "check:T4", "impl:T5"])

    def test_prompts_are_short_and_lead_to_the_brief(self):
        start = started(THREE.replace("Do: Write it.", "Risk: high\nDo: Write it.", 1))
        calls = {c["label"]: c["prompt"] for c in self.play(start=start)["calls"]}
        self.assertIn(COMMAND + 'start "C:/r/run" "C:/r/run/plan.md" "C:/r" --python "python"\n', calls["start"])
        for label, rest in (("impl:T2", "implement --task T2"), ("check:T1", "check --task T1"), ("review", "review")):
            prompt = calls[label]
            self.assertIn(f'{COMMAND}brief "C:/r/run" {rest}\n', prompt)
            self.assertIn("Follow the brief it prints from start to finish. It is your instruction for this task.", prompt)
            self.assertLess(len(prompt.split()), 90)
        self.assertNotIn("docs/greet guide.md", calls["impl:T2"])  # the brief holds the task
        played = self.play(args={**ARGS, "python": "py -3"})
        for call in played["calls"]:
            self.assertIn('py -3 "C:/s/vafer_build.py" ', call["prompt"])
        self.assertIn('--python "py -3"\n', played["calls"][0]["prompt"])

    def test_the_trailer_reaches_start_as_given(self):
        start, line, other = COMMAND + 'start "C:/r/run" "C:/r/run/plan.md" "C:/r" --python "python"', "Co-Authored-By: Bot ş <bot@x.invalid>", "Change-Id: 1"
        for more, options in (({}, ""), ({"trailer": None}, ""), ({"trailer": []}, ""), ({"trailer": line}, f' --trailer "{line}"'),
                              ({"trailer": [line, other]}, f' --trailer "{line}" --trailer "{other}"')):
            with self.subTest(more):
                calls = self.play(args={**ARGS, **more})["calls"]
                self.assertIn(f"\nCommand: {start}{options}\n", calls[0]["prompt"])
                self.assertEqual([c["label"] for c in calls if "--trailer" in c["prompt"]], ["start"] if options else [])

    def test_a_malformed_trailer_starts_no_agent(self):
        """The workflow and the script refuse the same lines."""
        for bad in ("", "no colon", "Token:", "Token: ", "Token:value", "Two words: x", "Tokén: x", "A: b\nC: d", "A: b\n", "A: b\u2028c",
                    "A: b\x85c", *(f"Token: a{mark}b" for mark in '"`$\\')):
            with self.subTest(bad):
                for given in (bad, ["Change-Id: 1", bad]):
                    played = self.play(args={**ARGS, "trailer": given})
                    self.assertEqual((played["calls"], played["result"]["ok"], played["result"]["workflow_ok"]), ([], False, False))
                    self.assertIn("trailer", played["result"]["error"])
                    self.assertIn(json.dumps(bad, ensure_ascii=False), played["result"]["error"])
                with self.assertRaises(vb.Refuse):
                    vb.trailer_lines([bad])

    def test_a_launcher_path_has_forward_slashes_and_quotes_only_around_a_space(self):
        plain, spaced, env = "C:/Python315/python.exe", "C:/my folder/python.exe", "C:/Program Files/Git/usr/bin/env.exe"
        hyphen, shared = "C:\\Users\\a\\OneDrive - Contoso\\venv\\python.exe", '"C:/Users/a/OneDrive - Contoso/venv/python.exe"'
        for given, shown in (("C:\\Python315\\python.exe", plain), (plain, plain), ("C:\\Python315\\python.exe -X utf8", plain + " -X utf8"),
                             ("C:\\my folder\\python.exe", f'"{spaced}"'), (f'"{spaced}"', f'"{spaced}"'),
                             ('"C:\\my folder\\python.exe" -X utf8', f'"{spaced}" -X utf8'), (f'"{plain}"', plain), ("py -3", "py -3"),
                             ("/usr/bin/env python3", "/usr/bin/env python3"), ("C:\\my folder\\python.exe -X utf8", f'"{spaced}" -X utf8'),
                             ("C:\\Program Files\\Git\\usr\\bin\\env.exe python -u", f'"{env}" python -u'),
                             ('"C:\\Program Files\\Git\\usr\\bin\\env.exe" python -u', f'"{env}" python -u'),
                             (hyphen, shared), (f"{hyphen} -X utf8", f"{shared} -X utf8"), (f"{hyphen} python3 -u", f"{shared} python3 -u"),
                             (f'"{hyphen}"', shared), (f'"{hyphen}" -X utf8', f"{shared} -X utf8")):
            with self.subTest(given):
                played = self.play(args={**ARGS, "python": given})
                command = shown + ' "C:/s/vafer_build.py" '
                for call in played["calls"]:
                    self.assertIn("\n" + command, call["prompt"].replace("\nCommand: ", "\n"))
                self.assertEqual(played["result"]["status"], command + 'status "C:/r/run"')
                self.assertIn('--python "' + shown.replace('"', "") + '"\n', played["calls"][0]["prompt"])

    def test_a_failed_gate_gets_one_fresh_agent(self):
        played = self.play(gateFails={"T1": 1}, stray=["src/t1.py", "notes.txt"])
        self.assertEqual(played["result"]["stray"], ["notes.txt"])  # a declared file is not stray
        self.assertEqual(self.labels(played), ["start", "impl:T1", "fix:T1", "impl:T2", "impl:T3", "review"])
        first, second = played["calls"][1:3]
        self.assertEqual((first["phase"], second["phase"], second["effort"]), ("Implement the plan", "Repair failed checks", "high"))
        self.assertEqual(first["prompt"], second["prompt"])  # the script adds the reason and the log to the brief
        self.assertEqual(played["result"]["done"], ["T1", "T2", "T3"])

    def test_a_second_fail_parks_the_task_and_skips_its_dependents(self):
        played = self.play(gateFails={"T1": 2})
        self.assertEqual(self.labels(played), ["start", "impl:T1", "fix:T1", "impl:T2", "review"])
        result = played["result"]
        self.assertEqual((result["done"], result["parked"], result["skipped"]), (["T2"], ["T1"], ["T3"]))
        self.assertEqual((result["ok"], result["workflow_ok"], result["result"]), (False, True, "FAIL"))
        shared = started(plan(block("T1", files="src/a.py"), block("T2", files="src/A.py, src/b.py"), block("T3", needs="T2")))
        played = self.play(start=shared, gateFails={"T1": 2})  # T2 would build on a file whose edits moved aside
        self.assertEqual(self.labels(played), ["start", "impl:T1", "fix:T1"])
        self.assertEqual((played["result"]["parked"], played["result"]["skipped"]), (["T1"], ["T2", "T3"]))

    def test_an_agent_without_a_result_is_settled_by_the_script(self):
        for how in ("fail", "none"):  # the agent dies, or reports that it ran no gate
            with self.subTest(how):
                played = self.play(**{how: ["impl:T2"]})
                self.assertEqual(self.labels(played), ["start", "impl:T1", "impl:T2", "record:T2", "fix:T2", "impl:T3", "review"])
                call = played["calls"][3]
                self.assertIn(f'{COMMAND}gate "C:/r/run" --blocked T2 {SILENT}\n', call["prompt"])
                self.assertEqual(call["effort"], "low")
                self.assertEqual(played["result"]["done"], ["T1", "T2", "T3"])
                played = self.play(**{how: ["impl:T2"], "recorded": ["T2"]})  # it had passed before the agent ended
                self.assertEqual(self.labels(played), ["start", "impl:T1", "impl:T2", "record:T2", "impl:T3", "review"])
                self.assertTrue(played["result"]["ok"])
                played = self.play(**{how: ["impl:T1", "fix:T1"]})
                self.assertEqual(self.labels(played)[1:6], ["impl:T1", "record:T1", "fix:T1", "record:T1", "impl:T2"])
                self.assertEqual(played["result"]["parked"], ["T1"])
                self.assertEqual(len({c["display"] for c in played["calls"]}), len(played["calls"]))
        for runner in ({"fail": ["impl:T1", "record:T1"]}, {"fail": ["impl:T1"], "recordError": "completed task has new edits"}):
            played = self.play(**runner)
            self.assertEqual(self.labels(played), ["start", "impl:T1", "record:T1"])
            self.assertEqual((played["result"]["ok"], played["result"]["done"]), (False, []))
            self.assertIn(runner.get("recordError", "T1"), played["result"]["error"])

    def test_a_risky_task_settled_as_passed_is_still_reviewed(self):
        start = started(THREE.replace("Do: Write it.", "Risk: high\nDo: Write it.", 1))
        played = self.play(start=start, fail=["impl:T1"], recorded=["T1"])
        self.assertEqual(self.labels(played)[1:5], ["impl:T1", "record:T1", "check:T1", "impl:T2"])

    def test_start_problems_stop_the_run_before_any_implementer(self):
        flagged = self.play(start={**START, "ok": False, "flags": [{"kind": "placeholder", "task": "T1", "detail": "x"}]})
        self.assertEqual((self.labels(flagged), flagged["result"]["ok"]), (["start"], False))
        self.assertEqual(flagged["result"]["flags"][0]["kind"], "placeholder")
        self.assertFalse(self.play(start=None)["result"]["ok"])
        refused = self.play(start={"ok": False, "error": "working tree has uncommitted changes"})
        self.assertIn("uncommitted", refused["result"]["error"])
        self.assertEqual(self.play(args={"plan": "p"})["result"]["ok"], False)

    def test_a_refusal_stops_the_run_with_what_it_has(self):
        played = self.play(refused={"impl:T2": "HEAD is not on vafer-build/run"})
        result = played["result"]
        self.assertEqual(self.labels(played), ["start", "impl:T1", "impl:T2"])
        self.assertEqual((result["ok"], result["workflow_ok"]), (False, False))
        self.assertIn("HEAD is not on vafer-build/run", result["error"])
        self.assertEqual((result["branch"], result["done"]), ("vafer-build/run", ["T1"]))

    def test_a_resume_names_the_unfinished_edits_and_builds_the_task(self):
        played = self.play(start={**START, "done": ["T1"], "tasks": START["tasks"][1:], "unfinished": ["docs/greet guide.md"]})
        self.assertEqual(self.labels(played), ["start", "impl:T2", "impl:T3", "review"])
        self.assertIn("Going on with unfinished edits: docs/greet guide.md", played["logs"])

    def test_limits_and_review_switch_shrink_the_run(self):
        played = self.play(args={**ARGS, "limits": {"tasks": 2}, "review": False})
        self.assertEqual(self.labels(played), ["start", "impl:T1", "impl:T2"])
        self.assertEqual((played["result"]["done"], played["result"]["dropped"]), (["T1", "T2"], ["T3"]))
        self.assertFalse(played["result"]["ok"])
        resumed = self.play(start={**START, "done": ["T1"], "tasks": START["tasks"][1:]})
        self.assertEqual(self.labels(resumed), ["start", "impl:T2", "impl:T3", "review"])
        self.assertEqual(resumed["result"]["done"], ["T1", "T2", "T3"])
        reviewless = {**START, "done": ["T1", "T2", "T3"], "tasks": []}
        self.assertEqual(self.labels(self.play(start=reviewless)), ["start", "review"])
        self.assertEqual(self.labels(self.play(start={**reviewless, "verified": True})), ["start"])  # nothing is left

    def test_delivery_depends_on_verification_and_review(self):
        for scenario in ({"review": {"verdict": "FAIL"}}, {"review": {"verdict": "INCOMPLETE"}},
                         {"review": {"suite_exit": 1}}, {"review": {"suite_exit": None}}, {"review": {"package_error": "missing"}},
                         {"fail": ["review"]}, {"args": {**ARGS, "review": False}}):
            self.assertFalse(self.play(**scenario)["result"]["ok"], scenario)

    def test_resume_keeps_the_fix_limit_and_the_parked_files(self):
        retry = self.play(start={**START, "retrying": ["T1"]}, gateFails={"T1": 1})
        self.assertEqual(self.labels(retry), ["start", "fix:T1", "impl:T2", "review"])
        parked = self.play(start={**START, "parked": ["T1"], "tasks": START["tasks"][1:], "held": ["src/t1.py"]})
        self.assertEqual(self.labels(parked), ["start", "impl:T2", "review"])
        for played in (retry, parked):
            self.assertEqual((played["result"]["parked"], played["result"]["skipped"]), (["T1"], ["T3"]))
            self.assertEqual(played["result"]["result"], "FAIL")
        held = self.play(start={**START, "parked": ["T9"], "held": ["SRC/t1.py"]})  # shared with the parked task
        self.assertEqual((held["result"]["skipped"], held["result"]["done"]), (["T1", "T3"], ["T2"]))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class IntegrationTest(RepoCase):
    """The workflow with the real script. The harness plays the agents: it runs the commands the prompts and briefs hold."""

    VALUE = "python -c \"import runpy; assert runpy.run_path('{0}')['x'] == {1}\""

    def task(self, tid, value, **more):
        return block(tid, f"Step {tid}", run=self.VALUE.format(f"src/{tid.lower()}.py", value), proof=None, **more)

    def play(self, text, edits, **scenario):
        self.run.mkdir(parents=True, exist_ok=True)
        (self.run / "plan.md").write_text(text, encoding="utf-8")
        args = {k: p.as_posix() for k, p in {"plan": self.run / "plan.md", "repo": self.repo, "run": self.run,
                                             "script": SCRIPT}.items()}
        out = subprocess.run(["node", str(HARNESS), str(WORKFLOW),
                              json.dumps({"args": args, "python": sys.executable, "edits": edits, **scenario})],
                             cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(out.returncode, 0, out.stderr)
        played = json.loads(out.stdout)
        return played, [c["label"] for c in played["calls"]], played["result"]

    def outcome(self):
        return [(e["task"], e["status"]) for e in self.ledger()]

    def test_pass_retry_park_and_skip_agree_everywhere(self):
        text = plan(self.task("T1", 1), self.task("T2", 2), self.task("T3", 3), self.task("T4", 4),
                    self.task("T5", 5, needs="T3"))
        wrong, edits = {"src/t3.py": "x = 0\n"}, {f"T{i}": [{f"src/t{i}.py": f"x = {i}\n"}] for i in (1, 2, 4, 5)}
        edits["T2"].insert(0, {"src/t2.py": "x = 1\n"})
        played, labels, result = self.play(text, {**edits, "T3": [wrong, wrong]})
        self.assertEqual(labels, ["start", "impl:T1", "impl:T2", "fix:T2", "impl:T3", "fix:T3", "impl:T4", "review"], played["logs"])
        self.assertEqual(self.outcome(), [("T1", "pass"), ("T2", "fail"), ("T2", "pass"), ("T3", "fail"), ("T3", "fail"), ("T4", "pass")])
        second = played["calls"][3]
        self.assertIn("## This is the second and last attempt\n", second["brief"])
        self.assertNotIn("second and last", played["calls"][2]["brief"])
        code, status = self.cli("status", self.run)
        self.assertEqual((code, status["result"], result["result"]), (1, "FAIL", "FAIL"))
        for key, ids in (("done", ["T1", "T2", "T4"]), ("parked", ["T3"]), ("skipped", ["T5"])):
            self.assertEqual((result[key], status[key]), (ids, ids))
        self.assertEqual(git(self.repo, "log", "--reverse", "--format=%s").splitlines()[1:],
                         ["T1: Step T1", "T2: Step T2", "T4: Step T4"])
        self.assertEqual(git(self.repo, "status", "--porcelain", "-uall"), "")
        self.assertEqual(status["unrecorded"], [])

    def test_an_agent_that_ends_early_costs_one_attempt(self):
        text = plan(self.task("T1", 1), self.task("T2", 2))
        edits = {"T1": [{"src/t1.py": "x = 1\n"}] * 2, "T2": [{"src/t2.py": "x = 2\n"}]}
        played, labels, result = self.play(text, edits, none=["impl:T1"])
        self.assertEqual(labels, ["start", "impl:T1", "record:T1", "fix:T1", "impl:T2", "review"], played["logs"])
        self.assertEqual(self.outcome(), [("T1", "fail"), ("T1", "pass"), ("T2", "pass")])
        self.assertEqual(self.ledger()[0]["reason"], "implementer blocked: the agent ended without a result")
        self.assertIn("The first one failed: implementer blocked: the agent ended without a result\n", played["calls"][3]["brief"])
        self.assertEqual((result["ok"], self.cli("status", self.run)[1]["result"]), (True, "PASS"))

    def test_a_pass_in_the_ledger_counts_when_the_agent_dies_after_it(self):
        text = plan(self.task("T1", 1), self.task("T2", 2))
        edits = {f"T{i}": [{f"src/t{i}.py": f"x = {i}\n"}] for i in (1, 2)}
        played, labels, result = self.play(text, edits, fail=["impl:T1"])
        self.assertEqual(labels, ["start", "impl:T1", "record:T1", "impl:T2", "review"], played["logs"])
        self.assertEqual(self.outcome(), [("T1", "pass"), ("T2", "pass")])
        self.assertEqual((result["ok"], result["done"]), (True, ["T1", "T2"]))

    def test_a_refusing_brief_stops_the_run(self):
        text = plan(self.task("T1", 1), self.task("T2", 2))
        edits = {"T1": [{"src/t1.py": "x = 1\n"}], "T2": [{"src/t2.py": "x = 2\n"}]}
        played, labels, result = self.play(text, edits, litter={"impl:T1": "left over.txt"})
        self.assertEqual(labels, ["start", "impl:T1", "impl:T2"])
        self.assertEqual((result["ok"], result["done"]), (False, ["T1"]))
        self.assertIn("T2 does not declare these changed files: left over.txt", result["error"])
        self.assertFalse((self.repo / "src/t2.py").exists())


if __name__ == "__main__":
    unittest.main()
