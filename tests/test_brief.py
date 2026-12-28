"""brief prints one role's instructions, parking moves a failed task aside, and a refused commit leaves the index alone."""
from __future__ import annotations

import io
import json
import os
import re
import stat
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest import mock

import test_build as build

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
BRIEFS = build.SKILL_DIR / "briefs"
MAX_BRIEF_WORDS = 440
SPEC = """# Greeting

## Acceptance

- AC1: greet() returns "hi".
- AC2: The page shows <b>hi</b>, never {{name}}.
- AC3: The docs name greet().
"""
DO = """Call greet() and keep {{x}} as it is.
Put the result between "<b>" and "</b>":

```python
## T9: not a heading
page = f"<b>{greet()}</b>"
```

Then stop."""
HEADER = f"Goal: Add a greeting.\nSuite: {build.OK}\nSpec: spec.md"


def covers(text, ids):
    return text.replace("\nDo:", f"\nCovers: {ids}\nDo:")


ONE = covers(build.block("T1", "Write greet", produces="greet(name: str, end: str)"), "AC1")
TWO = covers(build.block("T2", "Write docs", files="docs/greet guide.md"), "AC3")
THREE = covers(build.block("T3", "Show the page", files="src/page.py, tests/test_page.py", needs="T1", run="python tests/test_page.py",
                           consumes="greet(name: str, end: str)", produces="page()", proof=None, do=DO), "AC2")
EXISTS = "python -c \"import os; assert os.path.exists('{}')\""


class BriefCase(build.RepoCase):
    def begin(self, *blocks, header=HEADER, options=(), spec=SPEC):
        self.run.mkdir(parents=True, exist_ok=True)
        if "Spec:" in header:
            (self.run / "spec.md").write_text(spec, encoding="utf-8")
        (self.run / "plan.md").write_text(build.plan(*blocks, header=header), encoding="utf-8")
        code, out = self.cli("start", self.run, self.run / "plan.md", self.repo, *options)
        self.assertEqual(code, 0, out)
        self.head = build.git(self.repo, "rev-parse", "HEAD")
        return out

    def three(self, **more):
        return self.begin(ONE, TWO, THREE, **more)

    def small(self, *blocks):
        """A run without a spec."""
        return self.begin(*blocks, header=f"Goal: Try it.\nSuite: {build.OK}")

    def gate(self, tid="T1", *extra):
        return self.cli("gate", self.run, "--tasks", tid, *extra)

    def build_one(self, tid="T1", name="src/t1.py"):
        self.write(name, "x = 1\n")
        code, out = self.gate(tid)
        self.assertEqual(code, 0, out)

    def printed(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = build.vb.main([str(a) for a in args])
        return code, buf.getvalue()

    def brief(self, role="implement", tid=None):
        code, text = self.printed("brief", self.run, role, *(["--task", tid] if tid else []))
        self.assertEqual(code, 0, text)
        return text

    def refused(self, *args):
        code, text = self.printed("brief", self.run, *args)
        self.assertEqual(code, 2, text)
        out = json.loads(text)
        self.assertIs(out["ok"], False)
        return out["error"]

    def command(self, *rest, python="python"):
        return " ".join([f'{python} "{build.SCRIPT.as_posix()}" {rest[0]} "{self.run.resolve().as_posix()}"', *rest[1:]])

    def snapshot(self):
        return {p.relative_to(self.repo).as_posix(): (p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
                for p in self.repo.rglob("*") if p.is_file() and not {".git", ".vafer"} & set(p.relative_to(self.repo).parts)}

    def dirty(self):
        return build.git(self.repo, "status", "--porcelain", "-uall")

    def hook(self, text):
        path = self.repo / ".git/hooks/pre-commit"
        path.write_text("#!/bin/sh\n" + text, encoding="utf-8", newline="\n")
        path.chmod(0o755)
        return path


class ImplementTest(BriefCase):
    def test_it_holds_everything_the_task_needs(self):
        self.three()
        self.build_one()
        before = self.snapshot()
        text = self.brief(tid="T3")
        for part in ("# T3 · Show the page\n", "Add a greeting.", f"Spec: {(self.run / 'spec.md').resolve().as_posix()} ",
                     f"in the working tree {self.repo.resolve().as_posix()}.",
                     "Your tests have to show:\n- AC2: The page shows <b>hi</b>, never {{name}}.\n",
                     ": src/page.py, tests/test_page.py\n", ": greet(name: str, end: str)\n", ": page()\n",
                     ": python tests/test_page.py\n", "\n" + DO + "\n", f"\n    {self.command('gate', '--tasks T3')}\n",
                     f"\n    {self.command('gate', '--blocked T3', '--reason')} \"<sentence>\"\n"):
            self.assertIn(part, text)
        self.assertNotIn("AC1", text)
        self.assertEqual(re.findall(r"\{\{.*?\}\}", text), ["{{name}}", "{{x}}"])
        self.assertNotIn("second and last attempt", text)
        self.assertNotIn("\n\n\n", text)
        self.assertEqual((self.snapshot(), self.dirty()), (before, ""))
        event = self.cli("doctor", self.run)[1]["events"][-1]
        self.assertEqual((event["action"], event["task"], event["result"]), ("brief", "T3", "ready"))

    def test_lines_without_a_value_are_left_out(self):
        self.small(build.block("T1"))
        text = self.brief(tid="T1")
        for part in ("Spec:", "Your tests have to show", "Already committed", "Later tasks rely on", "{{"):
            self.assertNotIn(part, text)
        self.assertIn("\n    python ", text)

    def test_every_command_uses_the_launcher_given_to_start(self):
        out = self.three(options=("--python", "py -3"))
        self.assertNotIn("python", out)  # start prints what it always did
        self.build_one()
        self.write("src/page.py", "x = 1\n")
        texts = [self.brief(tid="T3"), self.brief("review")]
        self.cli("start", self.run, self.run / "plan.md", self.repo)  # refused: the task's edits are there
        (self.repo / "src/page.py").unlink()
        self.assertEqual(self.cli("start", self.run, self.run / "plan.md", self.repo)[0], 0)
        texts.append(self.brief(tid="T3"))  # a plain resume keeps the launcher
        for text in texts:
            commands = [line for line in text.splitlines() if "vafer_build.py" in line]
            self.assertEqual(len(commands), 2, text)
            for line in commands:
                self.assertTrue(line.startswith('    py -3 "'), line)

    def test_edits_of_the_task_itself_are_fine_and_others_are_named(self):
        self.three()
        self.write("src/t1.py", "x = 1\n")
        self.assertIn("# T1", self.brief(tid="T1"))
        self.write("notes/other file.txt", "mine\n")
        self.assertIn("notes/other file.txt", self.refused("implement", "--task", "T1"))
        self.assertTrue((self.repo / "notes/other file.txt").exists())

    def test_it_refuses_a_task_that_cannot_be_built_now(self):
        self.three()
        self.assertIn("T3 needs a passing commit for T1", self.refused("implement", "--task", "T3"))
        self.assertIn("T9", self.refused("implement", "--task", "T9"))
        self.assertIn("--task", self.refused("implement"))
        self.assertIn("poet", self.refused("poet", "--task", "T1"))
        self.build_one()
        self.assertIn("T1 is done", self.refused("implement", "--task", "T1"))
        for _ in range(2):
            self.assertEqual(self.cli("gate", self.run, "--blocked", "T2")[0], 1)
        self.assertIn("T2", self.refused("implement", "--task", "T2"))
        self.assertIn("run.json", json.loads(self.printed("brief", self.run.with_name("none"), "review")[1])["error"])
        (self.run / "spec.md").write_text(SPEC + "\nMore.\n", encoding="utf-8")
        self.assertIn("plan or spec changed", self.refused("implement", "--task", "T3"))

    def test_it_waits_for_the_review_of_a_risky_task(self):
        risky = build.block("T1", run=EXISTS.format("src/t1.py"), proof=None).replace("\nDo:", "\nRisk: high\nDo:")
        self.small(risky, build.block("T2"))
        self.build_one()
        self.assertIn("independent task review required: T1", self.refused("implement", "--task", "T2"))

    def test_an_interrupted_gate_is_reported_and_left_alone(self):
        self.small(build.block("T1"))
        marker = self.run / "removed.json"
        marker.write_text("{}", encoding="utf-8")
        self.assertIn("removed.json", self.refused("implement", "--task", "T1"))
        self.assertEqual(marker.read_text(encoding="utf-8"), "{}")

    def test_the_second_attempt_gets_the_reason_the_log_and_its_rules(self):
        self.small(build.block("T1", run=build.FAIL))
        self.write("src/t1.py", "x = 1\n")
        self.assertEqual(self.gate()[0], 1)
        text = self.brief(tid="T1")
        logs = (self.run / "logs").resolve().as_posix()
        for part in ("## This is the second and last attempt\n", "The first one failed: exit 3\n", f"Its log is {logs}/T1.log.",
                     f"into {logs}/T1-debug.md "):
            self.assertIn(part, text)
        self.assertNotIn("{{", text)

    def test_a_blocked_attempt_keeps_its_reason(self):
        self.small(build.block("T1"))
        code, out = self.cli("gate", self.run, "--blocked", "T1", "--reason", "needs\n config.py")
        self.assertEqual((code, out["failed"]), (1, ["T1"]), out)
        self.assertEqual(self.ledger()[-1]["reason"], "implementer blocked: needs config.py")
        self.assertIn("The first one failed: implementer blocked: needs config.py\n", self.brief(tid="T1"))
        for bad in (("--tasks", "T1", "--reason", "x"), (), ("--blocked", "T9")):
            self.assertEqual(self.cli("gate", self.run, *bad)[0], 2, bad)
        self.assertEqual(len(self.ledger()), 1)

    def test_a_blocked_call_for_a_task_that_passed_answers_with_the_pass(self):
        self.small(build.block("T1"))
        self.build_one()
        code, out = self.cli("gate", self.run, "--blocked", "T1", "--reason", "the agent ended without a result")
        self.assertEqual((code, out["passed"], out["results"][0]["status"]), (0, ["T1"], "pass"), out)
        self.assertEqual(len(self.ledger()), 1)


class ReviewerTest(BriefCase):
    def risky(self, run, proof=None):
        text = build.block("T1", "Write greet", run=run, proof=proof).replace("\nDo:", "\nRisk: high\nCovers: AC1\nDo:")
        self.begin(text, spec="- AC1: greet() returns \"hi\".\n")
        self.logs = (self.run / "logs").resolve().as_posix()

    def test_check_names_the_commit_the_review_and_the_logs(self):
        self.risky(EXISTS.format("src/t1.py"))
        self.assertIn("T1", self.refused("check", "--task", "T1"))  # nothing to review yet
        self.build_one()
        commit = self.ledger()[-1]["commit"]
        text = self.brief("check", "T1")
        for part in ("# T1 · ", f"Commit: {commit}\n", f"`git show {commit}`", f"Test log: {self.logs}/T1.log\n",
                     f"without the change: {self.logs}/T1-removed.log\n", f"Write {self.logs}/T1-review.json ",
                     f'{{"task": "T1", "commit": "{commit}", ', "- AC1: greet() returns \"hi\".\n", self.command("status")):
            self.assertIn(part, text)
        for part in ("-emptied.log", "Built without", "{{"):
            self.assertNotIn(part, text)
        (self.run / "logs/T1-emptied.log").write_text("$ x\nran\n", encoding="utf-8")
        self.assertIn(f"emptied: {self.logs}/T1-emptied.log\n", self.brief("check", "T1"))

    def test_check_of_an_exempt_task_shows_the_reason_instead(self):
        self.risky(build.OK, proof="exempt: a pure rename")
        self.build_one()
        text = self.brief("check", "T1")
        self.assertIn("because: a pure rename\n", text)
        self.assertIn(f"Test log: {self.logs}/T1.log\n", text)
        for part in ("-removed.log", "-emptied.log"):
            self.assertNotIn(part, text)

    def test_check_is_for_risky_tasks(self):
        self.small(build.block("T1"))
        self.build_one()
        self.assertIn("T1", self.refused("check", "--task", "T1"))
        self.assertIn("--task", self.refused("check"))

    def test_review_lists_criteria_and_the_tests_nobody_could_prove(self):
        opens = "python -c \"open('src/t1.py').close()\""
        self.begin(ONE.replace(build.OK, opens).replace("Proof: exempt: fixture command\n", ""), TWO, THREE)
        self.build_one()
        self.build_one("T2", "docs/greet guide.md")
        text = self.brief("review")
        self.assertIn("Criteria:\n- AC1: greet() returns \"hi\".\n- AC2: The page shows <b>hi</b>, never {{name}}.\n"
                      "- AC3: The docs name greet().\n", text)
        reason = self.ledger()[0]["proof"]["reason"]
        self.assertIn("FileNotFoundError", reason)
        self.assertIn(f"\n- T1 Write greet: {reason}\n", text)
        self.assertIn("\n- T2 Write docs: fixture command\n", text)
        run = self.run.resolve().as_posix()
        for part in (f"Plan: {run}/plan.md\n", f"Spec: {run}/spec.md\n", f"## 3. Write {run}/review.json\n",
                     self.command("package"), self.command("status")):
            self.assertIn(part, text)

    def test_review_without_open_tests_or_a_spec(self):
        self.small(build.block("T1", run=EXISTS.format("src/t1.py"), proof=None))
        self.build_one()
        text = self.brief("review")
        for part in ("Criteria:", "Spec:", "could not prove", "without a run that proves", "{{", "\n\n\n"):
            self.assertNotIn(part, text)


class ParkingTest(BriefCase):
    HEAD = {"price.txt": b"one\ntwo\nthree\n", "gone.txt": b"kept in HEAD\n", "veri/\xf6l\xe7\xfc.bin": b"\x00\xfe\r\n\x80",
            "run.sh": b"#!/bin/sh\n", "untouched.txt": b"same\n"}
    WORK = {"price.txt": b"one\r\n2\nthree \n", "pkg/new/deep.txt": b"no line break at the end", "veri/\xf6l\xe7\xfc.bin": b"\xff\x00\r\n\n\x81",
            "run.sh": b"#!/bin/sh\necho hi\n", "empty.txt": b""}

    def put(self, files):
        for name, data in files.items():
            self.write(name, "")
            (self.repo / name).write_bytes(data)

    def prepare(self, run=build.FAIL, work=None, **config):
        for key, value in {"autocrlf": "false", **config}.items():
            build.git(self.repo, "config", "core." + key, value)
        self.put(self.HEAD)
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        for name in self.HEAD:  # the files as a checkout writes them
            (self.repo / name).unlink()
        build.git(self.repo, "checkout", "-q", "--", ".")
        files = ", ".join([*self.HEAD, "pkg/new/deep.txt", "empty.txt"])
        self.small(build.block("T1", files=files, run=run), build.block("T2"),
                   build.block("T3", files="untouched.txt"), build.block("T4", needs="T1"))
        self.clean, self.index = self.snapshot(), build.git(self.repo, "ls-files", "--stage")
        self.put(work or self.WORK)
        (self.repo / "gone.txt").unlink()
        (self.repo / "run.sh").chmod(0o755)
        self.work = self.snapshot()
        self.patch = self.run.resolve() / "logs/T1-parked.patch"

    def fail_twice(self, *extra):
        code, out = self.gate("T1", *extra)
        self.assertEqual((code, self.snapshot()), (1, self.work), out)  # the first failure leaves the edits for the second
        self.assertFalse(self.patch.exists())
        self.assertNotIn("patch", out["results"][0])
        code, out = self.gate("T1", *extra)
        self.assertEqual(code, 1, out)
        self.assertEqual(out["results"][0]["patch"], str(self.patch))
        self.assert_parked()

    def assert_parked(self):
        self.assertEqual(self.snapshot(), self.clean)
        self.assertEqual(self.dirty(), "")
        self.assertEqual(build.git(self.repo, "ls-files", "--stage"), self.index)
        self.assertEqual(build.git(self.repo, "diff", "--cached", "HEAD"), "")
        self.assertFalse(list(self.run.glob("parked.index*")) + list(self.run.glob("removed.json*")))
        out = self.cli("status", self.run)[1]
        self.assertEqual((out["parked"], out["patches"]), (["T1"], {"T1": str(self.patch)}))

    def restore(self):
        """Run the command from the first line of the patch."""
        command = self.patch.read_bytes().split(b"\n")[0].decode("utf-8").partition(": ")[2]
        self.assertRegex(command, r"^git -c \S+ apply .vafer/build/\S+/logs/T1-parked.patch$")
        subprocess.run(command, shell=True, cwd=self.repo, check=True, capture_output=True)
        self.assertEqual(self.snapshot(), self.work)

    def test_two_failures_move_the_edits_into_a_patch(self):
        self.prepare()
        self.fail_twice()
        self.assertIn("T1", self.refused("implement", "--task", "T1"))
        self.build_one("T2", "src/t2.py")
        self.write("untouched.txt", "changed\n")
        code, out = self.gate("T3")  # shares a file with the parked task
        self.assertEqual((code, "unfinished attempt" in out["error"]), (2, True), out)
        self.assertIn("unfinished attempt", self.refused("implement", "--task", "T3"))
        build.git(self.repo, "restore", "untouched.txt")
        self.assertIn("T4 needs a passing commit for T1", self.gate("T4")[1]["error"])
        self.clean = self.snapshot()
        build.git(self.repo, "apply", str(self.patch))
        self.work = {**self.work, "src/t2.py": self.clean["src/t2.py"]}
        self.assertEqual(self.snapshot(), self.work)

    def test_two_blocked_attempts_park_the_edits_too(self):
        self.prepare(run=build.OK)
        self.fail_twice("--blocked", "T1")
        self.build_one("T2", "src/t2.py")
        self.assertEqual(self.cli("gate", self.run, "--blocked", "T1")[0], 2)  # no third attempt

    def test_line_endings_survive_under_autocrlf(self):
        self.prepare(autocrlf="true", work={**self.WORK, "price.txt": b"one\r\ntwo\r\nfour\r\n"})
        self.assertEqual(self.clean["price.txt"][0], b"one\r\ntwo\r\nthree\r\n")
        self.fail_twice()
        self.restore()

    def test_line_endings_survive_under_a_text_attribute(self):
        self.write(".gitattributes", "* text=auto\n")
        self.prepare(eol="crlf")
        self.assertEqual(self.clean["price.txt"][0], b"one\r\ntwo\r\nthree\r\n")
        self.fail_twice()
        self.restore()

    def test_staged_edits_leave_no_trace_in_the_index(self):
        self.prepare()
        build.git(self.repo, "add", "-A")
        self.fail_twice()
        self.restore()

    def test_a_task_without_edits_has_no_patch(self):
        self.small(build.block("T1", run=build.FAIL), build.block("T2"))
        for _ in range(2):
            code, out = self.gate()
            self.assertEqual(code, 1)
            self.assertNotIn("patch", out["results"][0])
        self.assertEqual(self.cli("status", self.run)[1]["patches"], {})

    def test_an_interruption_while_parking_is_finished_by_the_next_command(self):
        import vafer_proof as proof
        self.prepare()
        self.gate()
        real, left = proof.put, [2]

        def put(*args):
            left[0] -= 1
            if not left[0]:
                raise KeyboardInterrupt
            return real(*args)
        with mock.patch.object(proof, "put", put), self.assertRaises(KeyboardInterrupt):
            self.gate()
        saved = self.patch.read_bytes()  # on disk before the first file changed
        self.assertTrue((self.run / "removed.json").exists())
        self.assertEqual(len(self.ledger()), 1)
        self.cli("gate", self.run, "--blocked", "T1", "--reason", "interrupted")
        self.assertEqual(self.patch.read_bytes(), saved)
        self.assert_parked()
        self.restore()

    def test_a_run_folder_given_as_a_relative_path(self):
        self.prepare()
        self.addCleanup(os.chdir, os.getcwd())
        for folder in (self.repo, self.repo.parent):  # git itself always runs in the project
            os.chdir(folder)
            code, out = self.cli("gate", self.run.resolve().relative_to(folder.resolve()), "--tasks", "T1")
            self.assertEqual(code, 1, out)
        self.assertEqual((out["results"][0]["reason"], out["results"][0]["patch"]), ("exit 3", str(self.patch)))
        self.assert_parked()
        self.build_one("T2", "src/t2.py")

    def test_an_attempt_is_recorded_even_when_the_edits_cannot_be_moved(self):
        import vafer_gate
        self.prepare()
        self.gate()
        with mock.patch.object(vafer_gate, "park", side_effect=ValueError("price.txt is locked")):
            code, out = self.gate()
        self.assertEqual((code, self.snapshot()), (1, self.work), out)
        self.assertIn("exit 3", self.ledger()[-1]["reason"])
        self.assertIn("price.txt is locked", self.ledger()[-1]["reason"])
        self.assertEqual(self.cli("status", self.run)[1]["parked"], ["T1"])


class HookTest(BriefCase):
    def refuse_then_commit(self, stage=()):
        self.write("src/b.py", "old\n")
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        self.small(build.block("T1", files="src/a.py, src/b.py, README.md"))
        self.write("src/a.py", "staged\n")
        self.write("src/b.py", "b = 2\n")
        for name in stage:
            build.git(self.repo, "add", name)
        self.write("src/a.py", "a = 1\n")
        (self.repo / "README.md").unlink()
        look = lambda: (build.git(self.repo, "ls-files", "--stage"), build.git(self.repo, "diff", "--cached"),  # noqa: E731
                        build.git(self.repo, "rev-parse", "HEAD"), self.snapshot())
        before, hook = look(), self.hook("echo hook says no\nexit 1\n")
        code, out = self.gate()
        self.assertEqual((code, out["results"][0]["reason"]), (1, "git add or commit failed; see the log"), out)
        self.assertIn("hook says no", out["results"][0]["tail"])
        self.assertEqual(look(), before)
        self.assertEqual({p.name for p in (self.repo / ".git").glob("index*")}, {"index"})
        hook.unlink()
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.dirty(), "")
        self.assertEqual(self.committed(), ["README.md", "src/a.py", "src/b.py"])
        self.assertEqual({p.name for p in (self.repo / ".git").glob("index*")}, {"index"})

    def test_a_refused_commit_leaves_the_index_as_it_was(self):
        self.refuse_then_commit()

    def test_also_when_a_file_was_staged_before_the_gate(self):
        self.refuse_then_commit(stage=("src/a.py",))


FORMAT = "if grep -q 'a=1' src/a.py; then echo 'a = 1' > src/a.py; {}; fi\n"  # a formatter that runs before the commit


class RewritingHookTest(BriefCase):
    """T1 owns src/a.py and src/b.py. Its test wants the value 1 and leaves a line in runs.log, which is in .git."""

    def prepare(self, hook, wanted="a == 1"):
        run = ("python -c \"open('.git/runs.log', 'a').write('x'); n = {}; exec(open('src/a.py').read(), n); a = n['a']; "
               f"assert {wanted}\"")
        self.small(build.block("T1", files="src/a.py, src/b.py", run=run), build.block("T2"))
        self.hook(hook)
        self.write("src/a.py", "a=1\n")

    def runs(self):
        return len((self.repo / ".git/runs.log").read_text(encoding="utf-8"))

    def assert_one_pass(self, code, out):
        self.assertEqual((code, out.get("passed"), len(self.ledger())), (0, ["T1"], 1), out)
        self.assertEqual((self.dirty(), build.git(self.repo, "diff", "--cached", "HEAD")), ("", ""))
        self.assertEqual(build.git(self.repo, "show", "HEAD:src/a.py"), "a = 1")
        self.assertEqual((self.ledger()[0]["commit"], build.git(self.repo, "rev-list", "--count", f"{self.head}..HEAD")),
                         (build.git(self.repo, "rev-parse", "HEAD"), "1"))
        self.assertEqual(self.runs(), 2)  # the second time on what the hook wrote
        self.assertEqual(self.gate()[0], 0)
        self.build_one("T2", "src/t2.py")

    def assert_failed(self, code, out, part):
        """Nothing is committed, the edits are still there, and the second failure can move them aside."""
        self.assertEqual((code, out.get("failed")), (1, ["T1"]), out)
        self.assertIn(part, out["results"][0]["reason"])
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.assertEqual(build.git(self.repo, "diff", "--cached", "HEAD"), "")
        self.assertIn("src/a.py", self.dirty())

    def test_a_hook_that_formats_and_stages_the_file(self):
        self.prepare(FORMAT.format("git add src/a.py"))
        self.assert_one_pass(*self.gate())

    def test_a_hook_that_formats_the_file_and_refuses_the_commit(self):
        self.prepare(FORMAT.format("exit 1"))
        self.assert_one_pass(*self.gate())

    def test_a_test_that_fails_on_the_rewritten_file(self):
        for end in ("git add src/a.py", "exit 1"):
            with self.subTest(end):
                self.tearDown()
                self.setUp()
                self.prepare(FORMAT.format(end).replace("a = 1", "a = 2"))
                self.assert_failed(*self.gate(), "as a commit hook rewrote them: exit 1")
                self.assertEqual((self.repo / "src/a.py").read_text(encoding="utf-8"), "a = 2\n")
                self.assertEqual(self.gate()[0], 1)
                self.assertEqual((self.dirty(), build.git(self.repo, "rev-parse", "HEAD")), ("", self.head))

    def test_a_second_rewrite_is_a_failure(self):
        self.prepare("echo '#' >> src/a.py\nexit 1\n")
        self.assert_failed(*self.gate(), "git add or commit failed")
        self.assertEqual(self.runs(), 2)
        self.tearDown()
        self.setUp()
        self.prepare("echo '#' >> src/a.py\n[ -e .git/once ] && git add src/a.py && exit 0\ntouch .git/once\nexit 1\n")
        self.assert_failed(*self.gate(), "a commit hook changed the tested files")
        self.assertEqual(self.runs(), 2)

    def test_a_version_in_the_commit_that_is_not_on_disk(self):
        self.prepare("blob=$(echo 'a = 1' | git hash-object -w --stdin)\ngit update-index --cacheinfo 100644,$blob,src/a.py\n")
        self.assert_failed(*self.gate(), "in the commit alone")
        self.assertEqual((self.repo / "src/a.py").read_text(encoding="utf-8"), "a=1\n")

    def test_a_file_of_nobody_in_the_commit_or_the_tree(self):
        for more in ("git add src/a.py extra.txt", "exit 1"):
            with self.subTest(more):
                self.tearDown()
                self.setUp()
                self.prepare(FORMAT.format("echo x > extra.txt; " + more))
                code, out = self.gate()
                self.assertEqual((code, out.get("failed"), self.runs()), (1, ["T1"], 1), out)


class IgnoredFileTest(BriefCase):
    def test_a_commit_without_a_declared_file_does_not_pass(self):
        self.write(".gitignore", "build/\n*.lock\n")
        self.write("old.lock", "1\n")
        build.git(self.repo, "add", "-f", ".gitignore", "old.lock")
        build.git(self.repo, "commit", "-q", "-m", "before")
        self.small(build.block("T1", files="build/prices.json, test_a.py, .gitignore, old.lock"))
        self.write("build/prices.json", "{}\n")
        self.write("test_a.py", "x = 1\n")
        self.write("old.lock", "2\n")  # tracked, so the pattern does not matter
        code, out = self.gate()
        self.assertEqual((code, out.get("failed")), (1, ["T1"]), out)
        self.assertEqual(out["results"][0]["reason"],
                         "git ignores these declared files, so the commit would lack them: build/prices.json")
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head)
        self.write(".gitignore", "*.lock\n")
        code, out = self.gate()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.committed(), [".gitignore", "build/prices.json", "old.lock", "test_a.py"])


class MessageTest(BriefCase):
    def test_a_project_can_ask_for_a_form(self):
        self.small(build.block("T1"), build.block("T2"))
        hook = self.repo / ".git/hooks/commit-msg"
        hook.write_text("#!/bin/sh\ngrep -Eq '^(feat|fix)' \"$1\"\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        self.write("src/t1.py", "x = 1\n")
        for bad in ("", "  ", "feat: a\nb", "feat: a\n"):
            code, out = self.gate("T1", "--message", bad)
            self.assertEqual((code, "--message" in out["error"]), (2, True), out)
        self.assertEqual(self.cli("gate", self.run, "--blocked", "T1", "--message", "feat: a")[0], 2)
        self.assertFalse((self.run / "ledger.jsonl").exists())
        code, out = self.gate("T1", "--message", "feat(export): write the header row")
        self.assertEqual(code, 0, out)
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%s"), "feat(export): write the header row")
        hook.unlink()
        self.build_one("T2", "src/t2.py")
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%s"), "T2: Step")

    def test_the_briefs_say_when_to_use_it(self):
        for name in ("implement", "fix"):
            text = (BRIEFS / f"{name}.md").read_text(encoding="utf-8")
            for part in ('add `--message "', "without double quotes, backticks and dollar signs", "formatter and linter"):
                self.assertIn(part, text, name)


BOT, SIGNED = "Co-Authored-By: Bot ş <bot@example.invalid>", "Signed-off-by: VAFER Test <test@example.invalid>"


class TrailerTest(BriefCase):
    def begin_with(self, *lines):
        self.small(build.block("T1"), build.block("T2"), build.block("T3"))
        return self.resume(*lines)

    def resume(self, *lines):
        code, out = self.start((self.run / "plan.md").read_text(encoding="utf-8"), *(x for line in lines for x in ("--trailer", line)))
        self.assertEqual(code, 0, out)

    def assert_message(self, subject, *lines):
        """The subject, an empty line and the trailers are the whole message, and git knows them as trailers."""
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%B"), "\n".join([subject, "", *lines]).strip())
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%(trailers)").splitlines(), list(lines))

    def test_a_task_commit_ends_with_every_trailer_in_its_order(self):
        self.begin_with(SIGNED, BOT + "  ")
        self.assertEqual(json.loads((self.run / "run.json").read_text(encoding="utf-8"))["trailers"], [SIGNED, BOT])
        self.build_one()
        self.assert_message("T1: Step", SIGNED, BOT)
        self.hook("sed -i 's/=2/ = 2/' src/t2.py && git add src/t2.py\n")  # a formatter
        self.write("src/t2.py", "x=2\n")
        code, out = self.gate("T2", "--message", "feat(export): write the header row")
        self.assertEqual((code, out.get("passed")), (0, ["T2"]), out)
        self.assertEqual(build.git(self.repo, "show", "HEAD:src/t2.py"), "x = 2")
        self.assert_message("feat(export): write the header row", SIGNED, BOT)

    def test_a_resume_keeps_the_trailers_or_replaces_them(self):
        self.begin_with(SIGNED, BOT)
        self.resume()
        self.build_one()
        self.assert_message("T1: Step", SIGNED, BOT)
        self.write("src/t2.py", "x = 1\n")  # the edits of the next task are no obstacle
        self.resume(BOT)
        self.build_one("T2", "src/t2.py")
        self.assert_message("T2: Step", BOT)
        path = self.run / "run.json"  # of a version that knew no trailers
        path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k != "trailers"}), encoding="utf-8")
        self.build_one("T3", "src/t3.py")
        self.assert_message("T3: Step")

    def test_a_malformed_trailer_is_refused_before_anything_changes(self):
        bad = ("", "no colon", "Token:", "Token: ", "Token:value", ": value", "Two words: x", "Tokén: x", "A: b\nC: d", "A: b\n",
               *(f"Token: a{mark}b" for mark in '"`$\\'))
        text = build.plan(build.block("T1"))
        for value in bad:
            with self.subTest(value):
                code, out = self.start(text, "--trailer", BOT, "--trailer", value)
                self.assertEqual((code, "--trailer" in out.get("error", "")), (2, True), out)
                self.assertEqual([p.name for p in self.run.iterdir()], ["plan.md"])
                self.assertEqual(build.git(self.repo, "branch", "--format=%(refname:short)"), "main")
        self.assertEqual(self.start(text, "--trailer", BOT)[0], 0)
        before = (self.run / "run.json").read_bytes()
        self.assertEqual(self.start(text, "--trailer", "no colon")[0], 2)
        self.assertEqual((self.run / "run.json").read_bytes(), before)

    def test_a_message_of_two_lines_names_the_trailer_option(self):
        self.begin_with()
        self.write("src/t1.py", "x = 1\n")
        code, out = self.gate("T1", "--message", f"feat: a\n\n{BOT}")
        self.assertEqual((code, "start --trailer" in out["error"], "run start again" in out["error"]), (2, True, True), out)
        self.assertNotIn("--trailer", self.gate("T1", "--message", " ")[1]["error"])
        self.assertIn("a commit to make", self.cli("gate", self.run, "--blocked", "T1", "--message", "a\nb")[1]["error"])
        self.resume(BOT)  # what the refusal advises works with the edits in the tree
        self.assertFalse((self.run / "ledger.jsonl").exists())


class HandMadeCommitTest(BriefCase):
    def test_status_and_card_name_it_and_keep_the_verdict(self):
        self.small(build.block("T1"))
        self.build_one()
        verdicts = []
        for step in ("gate only", "by hand"):
            if step == "by hand":
                self.write("other.txt", "x\n")
                build.git(self.repo, "add", "other.txt")
                build.git(self.repo, "commit", "-q", "-m", "Fix ölçü | by hand")
            head = self.cli("package", self.run)[1]["head"]
            (self.run / "review.json").write_text(json.dumps({"head": head, "findings": []}), encoding="utf-8")
            code, out = self.cli("status", self.run)
            verdicts.append((code, out["result"], out["reasons"]))
            named = [f"{head[:7]} Fix ölçü | by hand"] if step == "by hand" else []
            self.assertEqual(out["unrecorded"], named)
        self.assertEqual(verdicts, [(0, "PASS", [])] * 2)
        points = (self.run / "card.md").read_text(encoding="utf-8").split("## Open points")[1]
        self.assertIn(f"{head[:7]} Fix ölçü \\| by hand", points)

    def test_the_card_names_the_parked_patch(self):
        self.small(build.block("T1", run=build.FAIL))
        self.write("src/t1.py", "x = 1\n")
        for _ in range(2):
            self.gate()
        self.cli("status", self.run)
        points = (self.run / "card.md").read_text(encoding="utf-8").split("## Open points")[1]
        self.assertRegex(points, r"\n- T1 Step · .*logs/T1-parked\.patch")
        code, out = self.cli("start", self.run, self.run / "plan.md", self.repo)  # nothing is left in the way
        self.assertEqual((code, out["parked"]), (0, ["T1"]), out)


class HygieneTest(BriefCase):
    def test_briefs_are_short_plain_used_and_complete(self):
        import vafer_brief
        seen, real = {}, vafer_brief.render

        def render(name, values):
            seen.setdefault(name, set()).update(values)
            return real(name, values)
        risky = build.block("T1").replace("\nDo:", "\nRisk: high\nDo:")
        self.small(risky)
        self.write("src/t1.py", "x = 1\n")
        with mock.patch.object(vafer_brief, "render", render):
            self.cli("gate", self.run, "--blocked", "T1")
            self.brief(tid="T1")
            self.assertEqual(self.gate()[0], 0)
            self.brief("check", "T1")
            self.brief("review")
            head = self.cli("package", self.run)[1]["head"]
            finding = {"file": "src/t1.py", "line": 1, "severity": "high", "claim": "Should be 2.", "evidence": "x = 1"}
            (self.run / "review.json").write_text(json.dumps({"head": head, "findings": [finding]}), encoding="utf-8")
            self.brief("fix")
            self.write("src/t1.py", "x = 2\n")
            self.assertEqual(self.cli("gate", self.run, "--fix", "--exempt", "a fixture")[0], 0)
            self.brief("review")
        files = {path.stem: path.read_text(encoding="utf-8") for path in BRIEFS.glob("*")}
        self.assertEqual(set(files), set(seen))
        self.assertLessEqual({"fix", "recheck"}, set(files))
        for name, text in files.items():
            with self.subTest(name):
                self.assertLessEqual(len(text.split()), MAX_BRIEF_WORDS)
                self.assertEqual(re.findall(r"\b(?!(?:UTF|JSON)\b)[A-Z]{3,}\b", text), [])
                self.assertLessEqual(set(re.findall(r"\{\{(.*?)\}\}", text)), seen[name])

    def test_render(self):
        from vafer_brief import render
        values = {"reason": "a {{log}} b \\1", "log": "x.log", "debug": "", "heading": "Again", "first": "", "found": ""}
        text = render("retry", values)
        self.assertIn("failed: a {{log}} b \\1\n", text)
        self.assertIn("Its log is x.log.", text)
        self.assertNotIn("Write the cause", text)
        del values["log"]
        with self.assertRaisesRegex(ValueError, "log"):
            render("retry", values)


if __name__ == "__main__":
    unittest.main()
