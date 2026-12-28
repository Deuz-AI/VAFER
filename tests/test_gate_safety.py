"""Two gates at once, a gate that dies late, torn records, git's index and names with brackets. Most tests use real processes."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

import test_brief as briefs
import test_build as build
import test_fix as fixes

setUpModule, tearDownModule = build.setUpModule, fixes.tearDownModule
LIMIT = 30  # seconds for whatever a test waits for
OLD, NEW, WRONG = (f"def net(p):\n    return {value}\n" for value in ("p", "p - 10", "p - 5"))
# Says that it runs, with or without the change, and waits until the test case lets it go on.
HOLD = '''import time
import unittest
from pathlib import Path
import price


class Price(unittest.TestCase):
    def test_net(self):
        room = Path(__file__).resolve().parents[2] / "signals"
        name = "with" if {changed} else "without"
        (room / name).touch()
        end = time.monotonic() + 60
        while not (room / (name + ".go")).exists() and time.monotonic() < end:
            time.sleep(0.02)
        self.{line}
'''
TEST = HOLD.format(changed="price.net(50) != 50", line="assertEqual(price.net(50), 40)")
RUN = "python -m unittest discover -s tests -p test_price.py"
SUITE = "python -m unittest discover -s tests"
PLAN = build.plan(build.block("T1", "Take ten off", files="price.py, tests/test_price.py", run=RUN, proof=None), build.block("T2"),
                  header=f"Goal: Prices\nSuite: {SUITE}")
# Runs a command and creates the given file as soon as it has to wait for another one.
WAITS = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import vafer_build, vafer_lock
real = vafer_lock.sleep
vafer_lock.sleep = lambda seconds: (Path(sys.argv[2]).touch(), real(seconds))
sys.exit(vafer_build.main(sys.argv[3:]))
"""
RUNNING = "still running"


class Processes(build.RepoCase):
    """Commands in processes of their own. All of them have ended before the folder goes."""

    def setUp(self):
        super().setUp()
        self.room, self.children = self.tmp / "signals", []
        self.room.mkdir()

    def tearDown(self):
        self.go("with", "without", "hook")
        for child in self.children:
            try:
                child.wait(60)
            except subprocess.TimeoutExpired:
                self.kill(child)
            child.stdout.close()
        super().tearDown()

    def go(self, *names):
        for name in names:
            (self.room / f"{name}.go").touch()

    def kill(self, child):
        """End the command alone, at once. What it started ends by the signals: a process that is killed while it starts
        another one can leave that one behind for good."""
        child.kill()
        child.wait(LIMIT)

    def begin_price(self, content=NEW, test=TEST, text=PLAN, options=()):
        """HEAD holds price.py; the task changes it and adds a test that waits."""
        self.write("price.py", OLD)
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        code, out = self.start(text, *options)
        self.assertEqual(code, 0, out)
        self.head = build.git(self.repo, "rev-parse", "HEAD")
        self.write("price.py", content)
        self.write("tests/test_price.py", test)

    def begin(self, *args, program=(build.SCRIPT,)):
        child = subprocess.Popen([sys.executable, *map(str, (*program, *args))], cwd=self.repo, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.children.append(child)
        return child

    def begin_waiting(self, *args, name="waiting"):
        """A command that has found another one at work."""
        child = self.begin(*args, program=("-c", WAITS, build.SCRIPT.parent, self.room / name))
        self.await_signal(name, child)
        return child

    def await_signal(self, name, child):
        end = time.monotonic() + LIMIT
        while not (self.room / name).exists():
            if child.poll() is not None:
                self.fail(f"it ended before the signal {name}: {child.stdout.read().decode('utf-8', 'replace')}")
            self.assertLess(time.monotonic(), end, f"no signal {name}")
            time.sleep(0.02)

    def held(self, *args, at="with"):
        """A gate whose test waits."""
        child = self.begin("gate", self.run, *(args or ("--tasks", "T1")))
        self.await_signal(at, child)
        return child

    def result(self, child):
        out = child.communicate(timeout=60)[0].decode("utf-8")
        return child.returncode, json.loads(out)

    def gate(self, tid="T1", *extra):
        return self.cli("gate", self.run, "--tasks", tid, *extra)

    def log_of(self, *args):
        return build.git(self.repo, "log", *args).splitlines()

    def files(self):
        """Every file of the project and of the run folder."""
        return {p.relative_to(self.repo).as_posix(): p.read_bytes() for p in self.repo.rglob("*")
                if p.is_file() and ".git" not in p.relative_to(self.repo).parts}

    def again(self):
        self.tearDown()
        self.setUp()

    def waiting_hook(self, name):
        script = self.room / "wait.py"
        script.write_text(WAIT, encoding="utf-8")
        return self.hook(name, f'exec "{Path(sys.executable).as_posix()}" "{script.as_posix()}" "{self.room.as_posix()}"\n')

    def hook(self, name, text):
        path = self.repo / ".git/hooks" / name
        path.write_text("#!/bin/sh\n" + text, encoding="utf-8", newline="\n")
        path.chmod(0o755)
        return path

    def same_answer(self, second, code, status, entries, first=("--tasks", "T1"), tid="T1"):
        """Start the first gate and the second command while it runs; both print the same."""
        one = self.held(*first)
        two = self.begin_waiting("gate", self.run, *second)
        self.go("with", "without")
        got, again = self.result(one), self.result(two)
        self.assertEqual(got, again)
        self.assertEqual((got[0], [(r["task"], r["status"]) for r in got[1]["results"]]), (code, [(tid, status)]), got)
        self.assertEqual([(e["task"], e["status"]) for e in self.ledger()], entries)
        return got[1]["results"][0]


class OneAtATime(Processes):
    def test_two_gates_on_one_task_leave_one_commit_and_one_answer(self):
        for second in (("--tasks", "T1"), ("--blocked", "T1", "--reason", "the agent ended")):
            with self.subTest(second[0]):
                self.again()
                self.begin_price()
                entry = self.same_answer(second, 0, "pass", [("T1", "pass")])
                self.assertEqual(entry["proof"]["result"], "proven")
                self.assertEqual(self.log_of("--format=%H %s", f"{self.head}..HEAD"), [f"{entry['commit']} T1: Take ten off"])
                self.assertEqual(self.committed(), ["price.py", "tests/test_price.py"])
                self.assertEqual(build.git(self.repo, "show", "HEAD:price.py") + "\n", NEW)
                self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")

    def test_a_failure_is_answered_with_its_log_and_its_patch(self):
        self.begin_price(WRONG)
        entry = self.same_answer(("--tasks", "T1"), 1, "fail", [("T1", "fail")])
        self.assertIn("AssertionError: 45 != 40", entry["tail"])
        self.assertEqual((Path(entry["log"]).name, "patch" in entry), ("T1.log", False))
        for path in self.room.iterdir():
            path.unlink()
        entry = self.same_answer(("--tasks", "T1"), 1, "fail", [("T1", "fail")] * 2)
        self.assertEqual(Path(entry["patch"]).name, "T1-parked.patch")
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), OLD)

    def test_package_and_start_wait_for_the_gate(self):
        for command in ("package", "start"):
            with self.subTest(command):
                self.again()
                self.begin_price()
                one = self.held()
                two = self.begin_waiting(command, self.run, *((self.run / "plan.md", self.repo) if command == "start" else ()))
                self.go("with", "without")
                commit = self.result(one)[1]["results"][0]["commit"]
                code, out = self.result(two)
                self.assertEqual(code, 0, out)
                if command == "start":
                    self.assertEqual((out["done"], out["unfinished"]), (["T1"], []))
                else:
                    self.assertEqual((out["head"], out["commits"], out["suite"]["result"]), (commit, 1, "PASS"))

    def test_who_cannot_wait_long_enough_leaves_no_trace(self):
        self.begin_price()
        one, before = self.held(), self.files()
        for args in (("gate", self.run, "--tasks", "T1"), ("gate", self.run, "--blocked", "T1"), ("package", self.run),
                     ("gate", self.run, "--fix")):
            with self.subTest(args[0::2]):
                code, out = self.cli(*args, "--timeout", "1")
                self.assertEqual((code, out["ok"], RUNNING in out["error"]), (2, False, True), out)
                self.assertEqual(self.files(), before)
        self.go("with", "without")
        self.assertEqual(self.result(one)[1]["passed"], ["T1"])

    def test_readers_say_that_a_gate_runs(self):
        self.begin_price()
        self.go("with")
        one = self.held(at="without")  # price.py is put back to HEAD now
        self.assertTrue((self.run / "removed.json").exists())
        started = time.monotonic()
        code, out = self.cli("brief", self.run, "implement", "--task", "T1")
        self.assertEqual((code, RUNNING in out["error"], "interrupted" in out["error"]), (2, True, False), out)
        code, out = self.cli("status", self.run)
        self.assertEqual((code, out["interrupted"]), (1, None))
        self.assertEqual((len([x for x in out["reasons"] if RUNNING in x]), "interrupted" in " ".join(out["reasons"])), (1, False))
        for command in ("finish", "doctor"):
            code, out = self.cli(command, self.run)
            self.assertEqual((code, out["interrupted"], RUNNING in (out["running"] or "")), (0, None, True), out)
        self.assertLess(time.monotonic() - started, 10)  # none of them waited
        self.go("without")
        self.assertEqual(self.result(one)[1]["passed"], ["T1"])
        self.assertIsNone(self.cli("finish", self.run)[1]["running"])

    def test_the_lock_ends_with_a_killed_gate(self):
        self.begin_price()
        self.kill(self.held())
        self.go("with", "without")
        nobody = self.room / "waited"
        code, out = self.result(self.begin("gate", self.run, "--tasks", "T1", "--timeout", "60",
                                           program=("-c", WAITS, build.SCRIPT.parent, nobody)))
        self.assertEqual((code, out.get("passed"), nobody.exists()), (0, ["T1"], False), out)
        self.assertTrue((self.repo / ".git/vafer.lock").is_file())

    def test_a_file_saved_between_the_test_and_the_commit_is_a_refusal(self):
        import vafer_gate
        self.begin_price()
        self.go("with", "without")
        real, index = vafer_gate.commit_task, build.git(self.repo, "ls-files", "--stage")

        def late(*args):
            self.write("price.py", WRONG)
            return real(*args)
        with mock.patch.object(vafer_gate, "commit_task", late):
            code, out = self.gate()
        self.assertEqual((code, "changed" in out.get("error", "")), (2, True), out)
        self.assertEqual((build.git(self.repo, "rev-parse", "HEAD"), build.git(self.repo, "ls-files", "--stage")), (self.head, index))
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), WRONG)
        self.assertEqual([(self.run / name).exists() for name in ("ledger.jsonl", "pending.json")], [False, False])


class OneCorrection(Processes, fixes.FixCase):
    """The same for gate --fix."""

    def ready_to_fix(self, content=fixes.NET_FIXED):
        self.ready()
        self.review(fixes.FINDING)
        self.write("price.py", content)
        self.write("tests/test_price.py", HOLD.format(changed="price.net(50) == 40 and price.net(5) != -5",
                                                      line="assertEqual(price.net(5), 0)"))
        self.notes.write_text("solved\n", encoding="utf-8")

    def test_two_corrections_leave_one_commit_and_one_answer(self):
        for second in (("--fix",), ("--fix", "--blocked", "--reason", "the agent ended")):
            with self.subTest(len(second)):
                self.again()
                self.ready_to_fix()
                entry = self.same_answer(second, 0, "pass", [("T1", "pass"), ("T2", "pass"), ("R1", "pass")], ("--fix",), "R1")
                self.assertEqual(self.log_of("--format=%H", f"{self.old}..HEAD"), [entry["commit"]])
                self.assertEqual(build.git(self.repo, "show", "HEAD:price.py") + "\n", fixes.NET_FIXED)

    def test_the_end_of_a_correction_waits_for_a_failing_attempt_and_ends_it(self):
        for second, entries, tree in ((("--fix",), 1, "M"), (("--fix", "--blocked", "--reason", "the agent ended"), 2, "")):
            with self.subTest(len(second)):
                self.again()
                self.ready_to_fix(fixes.NET_FIXED.replace("max(0,", "max(1,"))
                one = self.held("--fix")
                two = self.begin_waiting("gate", self.run, *second)
                self.go("with", "without")
                results = [self.result(child) for child in (one, two)]
                self.assertEqual([code for code, _ in results], [1, 1], results)
                self.assertEqual(len({out["results"][0]["reason"] for _, out in results}), 1)
                self.assertEqual([e.get("final", False) for e in self.ledger()[2:]], [False, True][:entries])
                self.assertEqual(build.git(self.repo, "status", "--porcelain")[:1], tree)

    def test_a_correction_whose_gate_died_after_the_commit_is_recorded(self):
        self.ready_to_fix()
        self.go("with", "without")
        self.waiting_hook("post-commit")
        self.kill(self.held("--fix", at="hook"))
        self.go("hook")
        commit = build.git(self.repo, "rev-parse", "HEAD")
        code, out = self.cli("gate", self.run, "--fix", "--blocked", "--reason", "the agent ended")
        self.assertEqual((code, out.get("passed")), (0, ["R1"]), out)
        entry = self.ledger()[-1]
        self.assertEqual((entry["commit"], entry["head"], len(entry["points"]), len(self.ledger())), (commit, self.old, 1, 3))


# A hook that waits, and refuses the commit when told so. Its own limit ends it when nobody lets it go.
WAIT = """import sys, time
from pathlib import Path
room = Path(sys.argv[1])
(room / "hook").touch()
end = time.monotonic() + 60
while not (room / "hook.go").exists() and time.monotonic() < end:
    time.sleep(0.02)
sys.exit((room / "hook.no").exists())
"""
FORMATS = "sed -i 's/p - 10/p - 5 - 5/' price.py && git add price.py\n"
REWRITTEN = NEW.replace("p - 10", "p - 5 - 5")


class DiedLate(Processes):
    def die(self, pre="", at="post-commit", options=(), message=()):
        """A gate that is killed while a hook of its commit runs."""
        self.begin_price(options=options)
        self.go("with", "without")
        if pre:
            self.hook("pre-commit", pre)
        hook = self.waiting_hook(at)
        self.kill(self.held("--tasks", "T1", *message, at="hook"))
        self.pending, lock = self.run / "pending.json", self.repo / ".git/index.lock"
        self.assertTrue(self.pending.is_file())
        self.assertFalse((self.run / "ledger.jsonl").exists())
        if at == "pre-commit":
            (self.room / "hook.no").touch()  # git ends too, without a commit
        self.go("hook")
        end = time.monotonic() + LIMIT
        while lock.exists() and time.monotonic() < end:
            time.sleep(0.02)
        hook.unlink()

    def begin_again(self):
        return self.cli("start", self.run, self.run / "plan.md", self.repo)

    def names(self):
        return [p.name for p in self.run.glob("pending.json*")]

    def test_the_next_command_records_the_commit(self):
        self.die()
        commit, record = build.git(self.repo, "rev-parse", "HEAD"), self.pending.read_bytes()
        self.assertNotEqual(commit, self.head)
        code, out = self.cli("brief", self.run, "implement", "--task", "T1")
        self.assertEqual((code, "pending.json" in out["error"]), (2, True), out)
        code, out = self.cli("status", self.run)
        self.assertEqual((out["interrupted"]["marker"], "pending.json" in " ".join(out["reasons"])), (str(self.pending.resolve()), True))
        for command in (("start",), ("gate", "--tasks", "T1"), ("gate", "--blocked", "T1", "--reason", "it ended"), ("package",)):
            with self.subTest(command[:2]):
                self.pending.write_bytes(record)
                (self.run / "ledger.jsonl").unlink(missing_ok=True)
                code, out = self.begin_again() if command == ("start",) else self.cli(command[0], self.run, *command[1:])
                self.assertEqual(code, 0, out)
                self.assertEqual([(e["task"], e["status"], e["commit"], e["exit"], e["proof"]["result"]) for e in self.ledger()],
                                 [("T1", "pass", commit, 0, "proven")])
                self.assertEqual((self.names(), build.git(self.repo, "rev-parse", "HEAD")), ([], commit))
                if command[0] == "gate":
                    self.assertEqual((out["passed"], out["results"][0]["commit"]), (["T1"], commit))
                elif command[0] == "start":
                    self.assertEqual(out["done"], ["T1"])
                status = self.cli("status", self.run)[1]
                self.assertEqual((status["done"], status["unrecorded"], status["interrupted"]), (["T1"], [], None))
        self.pending.write_bytes(record)  # the gate died after its ledger line
        self.assertEqual(self.begin_again()[1]["done"], ["T1"])
        self.assertEqual((len(self.ledger()), self.names()), (1, []))

    def test_a_commit_that_a_hook_rewrote_is_taken_back(self):
        self.die(pre=FORMATS)
        self.assertIn("5 - 5", build.git(self.repo, "show", "HEAD:price.py"))
        code, out = self.begin_again()
        self.assertEqual((code, out.get("done"), sorted(out.get("unfinished", []))), (0, [], ["price.py", "tests/test_price.py"]), out)
        self.assertEqual((build.git(self.repo, "rev-parse", "HEAD"), self.names()), (self.head, []))
        self.assertEqual(build.git(self.repo, "diff", "--cached"), "")
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), REWRITTEN)
        self.assertEqual(self.gate()[1].get("passed"), ["T1"])
        self.assertEqual(build.git(self.repo, "show", "HEAD:price.py") + "\n", REWRITTEN)

    def test_a_commit_with_a_trailer_is_recognized_after_the_gate_died(self):
        line = "Co-Authored-By: Bot <bot@example.invalid>"
        for pre in ("", FORMATS):  # its own commit gets its entry, one that a hook rewrote is known by its message
            with self.subTest(pre):
                self.again()
                self.die(pre=pre, options=("--trailer", line))
                commit, message = build.git(self.repo, "log", "-1", "--format=%H%n%B").split("\n", 1)
                self.assertEqual(message, f"T1: Take ten off\n\n{line}")
                self.assertEqual(json.loads(self.pending.read_text(encoding="utf-8"))["message"], message)
                code, out = self.begin_again()
                self.assertEqual((code, out.get("done"), self.names()), (0, [] if pre else ["T1"], []), out)
                self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.head if pre else commit)
                if not pre:
                    self.assertEqual([(e["task"], e["status"], e["commit"]) for e in self.ledger()], [("T1", "pass", commit)])

    def test_a_blank_after_the_message_does_not_hide_a_commit_with_a_trailer(self):
        """git drops the blank, so the record must not have it: a commit that a hook rewrote is known by its message."""
        line = "Co-Authored-By: Bot <bot@example.invalid>"
        self.die(pre=FORMATS, options=("--trailer", line), message=("--message", "feat: ten off  "))
        self.assertEqual(build.git(self.repo, "log", "-1", "--format=%B"), f"feat: ten off\n\n{line}")
        self.assertEqual(json.loads(self.pending.read_text(encoding="utf-8"))["message"], f"feat: ten off\n\n{line}")
        self.assertEqual(self.begin_again()[0], 0)
        self.assertEqual((build.git(self.repo, "rev-parse", "HEAD"), self.names()), (self.head, []))

    def test_a_commit_made_by_hand_keeps_its_place(self):
        for at, parent in (("post-commit", "HEAD~2"), ("pre-commit", "HEAD~1")):
            with self.subTest(at):
                self.again()
                self.die(at=at)
                self.write("mine.txt", "by hand\n")
                build.git(self.repo, "add", "mine.txt")
                build.git(self.repo, "commit", "-q", "--only", "-m", "By hand", "--", "mine.txt")
                commit = build.git(self.repo, "rev-parse", "HEAD")
                self.assertEqual(build.git(self.repo, "rev-parse", parent), self.head)
                before = self.files()
                code, out = self.begin_again()
                self.assertEqual((code, out.get("done")), (0, []), out)
                self.assertEqual((build.git(self.repo, "rev-parse", "HEAD"), self.names()), (commit, []))
                self.assertFalse((self.run / "ledger.jsonl").exists())
                self.assertEqual([self.files()[name] for name in ("price.py", "mine.txt")],
                                 [before[name] for name in ("price.py", "mine.txt")])

    def test_a_git_process_that_outlives_the_gate_is_waited_for(self):
        """Its commit comes after the gate has ended, so the record must not go before."""
        import vafer_lock
        self.begin_price()
        self.go("with", "without")
        self.waiting_hook("pre-commit")
        child = self.held(at="hook")
        self.kill(child)
        real = vafer_lock.sleep
        with mock.patch.object(vafer_lock, "sleep", lambda seconds: (self.go("hook"), real(seconds))):
            code, out = self.begin_again()
        self.assertEqual((code, out.get("done")), (0, ["T1"]), out)
        self.assertEqual(self.ledger()[0]["commit"], build.git(self.repo, "rev-parse", "HEAD"))

    def test_nothing_is_pending_after_a_pass_a_failure_or_a_refusal(self):
        self.begin_price()
        self.go("with", "without")
        hook = self.hook("pre-commit", 'cp "$(git rev-parse --show-toplevel)/.vafer/build/2026-12-04-greet/pending.json" ../signals/\nexit 1\n')
        self.assertEqual(self.gate()[0], 1)
        self.assertEqual(self.names(), [])
        kept = json.loads((self.room / "pending.json").read_text(encoding="utf-8"))
        self.assertEqual((kept["head"], kept["message"], kept["entry"]["task"], kept["entry"]["status"]),
                         (self.head, "T1: Take ten off", "T1", "pass"))
        self.assertRegex(kept["tree"], "^[0-9a-f]{40}$")
        hook.unlink()
        self.assertEqual((self.gate()[0], self.names()), (0, []))

    def test_a_fresh_run_refuses_an_old_record(self):
        for name in ("pending.json", "pending.json.tmp"):
            with self.subTest(name):
                self.again()
                self.write(f"{self.run.relative_to(self.repo).as_posix()}/{name}", "{}")
                with (self.repo / ".git/info/exclude").open("a", encoding="utf-8") as file:
                    file.write("\n/.vafer/\n")
                code, out = self.start(PLAN)
                self.assertEqual((code, f"existing build output {name}," in out.get("error", "")), (2, True), out)
                self.assertEqual((self.run / name).read_text(encoding="utf-8"), "{}")


class RecordsAndIndex(Processes):
    def setUp(self):
        super().setUp()
        self.go("with", "without")

    def test_a_torn_line_costs_no_later_entry(self):
        self.begin_price()
        (self.run / "ledger.jsonl").write_bytes(b'{"task": "T1", "status": "fa')
        with (self.run / "events.jsonl").open("ab") as file:
            file.write(b'{"time": "2026-12')
        self.assertEqual(self.gate()[0], 0)
        self.assertEqual(self.cli("status", self.run)[1]["done"], ["T1"])
        out = self.cli("doctor", self.run)[1]
        self.assertEqual((out["unreadable"], [e["action"] for e in out["events"]]), (1, ["start", "gate"]))
        self.assertEqual(self.gate()[0], 0)
        self.assertEqual(len((self.run / "ledger.jsonl").read_bytes().splitlines()), 2)

    def test_a_line_break_that_only_python_knows_splits_no_entry(self):
        self.begin_price()
        self.cli("gate", self.run, "--blocked", "T1", "--reason", "one\u2028two\x85three")
        self.assertEqual(self.gate("T1")[0], 0)
        self.assertEqual(self.cli("status", self.run)[1]["done"], ["T1"])
        import vafer_run
        self.assertEqual([e["status"] for e in vafer_run.ledger(self.run)["T1"]], ["fail", "pass"])

    def test_git_mv_and_git_rm_pass(self):
        test = TEST.replace("import price", "import prices as price")
        text = PLAN.replace("Files: price.py,", "Files: price.py, prices.py, gone.py,")
        self.write("gone.py", "x = 1\n")
        self.begin_price(OLD, test, text)
        build.git(self.repo, "mv", "price.py", "prices.py")
        build.git(self.repo, "rm", "-q", "gone.py")
        self.write("prices.py", NEW)
        look = lambda: (build.git(self.repo, "ls-files", "--stage"), build.git(self.repo, "status", "--porcelain"))  # noqa: E731
        before, hook = look(), self.hook("pre-commit", "echo no\nexit 1\n")
        code, out = self.gate()
        self.assertEqual((code, "no" in out["results"][0]["tail"].splitlines()), (1, True), out)
        self.assertEqual(look(), before)
        hook.unlink()
        code, out = self.gate()
        self.assertEqual((code, out.get("passed")), (0, ["T1"]), out)
        self.assertEqual(build.git(self.repo, "show", "--no-renames", "--name-status", "--format=", "HEAD").split(),
                         ["D", "gone.py", "D", "price.py", "A", "prices.py", "A", "tests/test_price.py"])
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")

    def test_a_lock_on_the_index_is_no_attempt(self):
        import vafer_lock
        takes = TEST.replace("        self.assertEqual", "        Path('.git/index.lock').touch()\n        self.assertEqual")
        for place, test in (("at the start", TEST), ("before the commit", takes)):
            with self.subTest(place):
                self.again()
                lock = self.repo / ".git/index.lock"
                self.begin_price(test=test)
                if test == TEST:
                    lock.touch()
                index = (self.repo / ".git/index").read_bytes()
                started = time.monotonic()
                with mock.patch.object(vafer_lock, "PATIENCE", 1):
                    code, out = self.gate()
                self.assertEqual((code, "index.lock" in out.get("error", "")), (2, True), out)
                self.assertGreater(time.monotonic() - started, 1)
                self.assertEqual([(self.run / name).exists() for name in ("ledger.jsonl", "pending.json")], [False, False])
                self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
                self.assertEqual((self.repo / ".git/index").read_bytes(), index)
                self.assertEqual((self.run / "logs/T1.log").exists(), test == takes)
                lock.unlink()
                self.write("tests/test_price.py", TEST)
                self.assertEqual(self.gate()[1].get("passed"), ["T1"])
        self.assertEqual(vafer_lock.PATIENCE, 5)

    def test_a_lock_that_goes_in_time_does_no_harm(self):
        import vafer_lock
        self.begin_price()
        lock = self.repo / ".git/index.lock"
        lock.touch()
        with mock.patch.object(vafer_lock, "sleep", lambda seconds: lock.unlink()):
            self.assertEqual(self.gate()[1].get("passed"), ["T1"])

    def test_a_locked_index_does_not_use_up_the_last_attempt(self):
        import vafer_lock
        lock = self.repo / ".git/index.lock"
        self.begin_price(WRONG)
        self.assertEqual(self.gate()[0], 1)
        self.write("tests/test_price.py", TEST.replace("        self.assertEqual", "        Path('.git/index.lock').touch()\n        self.assertEqual"))
        with mock.patch.object(vafer_lock, "PATIENCE", 0.2):
            code, out = self.gate()
        self.assertEqual((code, len(self.ledger())), (2, 1), out)
        lock.unlink()
        self.write("tests/test_price.py", TEST)
        code, out = self.gate()
        self.assertEqual((code, "patch" in out["results"][0], len(self.ledger())), (1, True, 2), out)


SLUG, PLAIN = "app/[slug]/page.py", "app/s/page.py"  # as a pattern the first name matches the second


class Brackets(briefs.BriefCase):
    def setUp(self):
        super().setUp()
        for name in (SLUG, PLAIN):
            self.write(name, "x = 0\n")
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")

    def begin_page(self):
        self.small(build.block("T1", files=SLUG, run="python -c \"assert open('app/[slug]/page.py').read() == 'x = 1\\n'\"", proof=None),
                   build.block("T2"))
        self.write(SLUG, "x = 1\n")

    def test_a_pass_commits_only_its_own_file(self):
        self.begin_page()
        seen = self.tmp / "seen.txt"
        self.hook(f"git diff --cached --name-only -- '*.py' > \"{seen.as_posix()}\"\nenv | grep PATHSPEC >> \"{seen.as_posix()}\"\n:\n")
        code, out = self.gate()
        self.assertEqual((code, out.get("passed")), (0, ["T1"]), out)
        self.assertEqual(out["results"][0]["proof"]["result"], "proven")
        self.assertEqual((self.committed(), self.dirty()), ([SLUG], ""))
        self.assertEqual(seen.read_text(encoding="utf-8").splitlines(), [SLUG])
        out = self.cli("package", self.run)[1]
        self.assertEqual((out["files"], out["suite"]["result"]), (1, "PASS"))
        self.assertIn(f"+++ b/{SLUG}\n", (self.run / "diff.patch").read_text(encoding="utf-8"))

    def test_git_takes_the_name_literally(self):
        import vafer_gate
        self.begin_page()
        self.write(PLAIN, "x = 1\n")
        with self.assertRaisesRegex(ValueError, PLAIN):  # an edit of nobody still stops the gate
            vafer_gate.snapshot(json.loads((self.run / "run.json").read_text(encoding="utf-8")), {"files": [SLUG]})
        made, reason = vafer_gate.commit_files(str(self.repo), [SLUG], "one", self.tmp / "x.log")
        self.assertEqual((made, reason), (build.git(self.repo, "rev-parse", "HEAD"), None))
        self.assertEqual((self.committed(), self.dirty()), ([SLUG], f"M {PLAIN}"))

    def test_a_parked_task_moves_only_its_own_file(self):
        self.begin_page()
        self.write(SLUG, "x = 2\n")
        for _ in range(2):
            code, out = self.gate()
            self.assertEqual(code, 1, out)
        self.assertEqual((self.dirty(), (self.repo / SLUG).read_text(encoding="utf-8")), ("", "x = 0\n"))
        patch = Path(out["results"][0]["patch"])
        self.assertEqual(re.findall(r"^\+\+\+ (.*)$", patch.read_text(encoding="utf-8"), re.M), [f"b/{SLUG}"])
        build.git(self.repo, "apply", str(patch))
        self.assertEqual(self.dirty(), f"M {SLUG}")

    def test_wildcards_stay_forbidden(self):
        flags = lambda name: [f["kind"] for f in build.vb.lint_text(build.plan(build.block("T1", files=name)))["flags"]]  # noqa: E731
        self.assertEqual([flags(name) for name in (SLUG, "app/*.py", "app/a?.py", "app/[[...slug]]/page.tsx")],
                         [[], ["bad-path"], ["bad-path"], []])
        text = (build.SKILL_DIR / "references/plan-format.md").read_text(encoding="utf-8")
        line = next(line for line in text.splitlines() if line.startswith("- `Files:`"))
        for part in ("`*`", "`?`", "comma", "semicolon", "[slug]"):
            self.assertIn(part, line)


def git_bash():
    """The bash that belongs to git. On the PATH of Windows there can be the one of WSL."""
    if os.name != "nt":
        return shutil.which("bash")
    for folder in Path(build.git(None, "--exec-path")).parents:
        if (folder / "bin/bash.exe").is_file():
            return str(folder / "bin/bash.exe")


class Launchers(briefs.BriefCase):
    def shown(self, launcher):
        self.assertEqual(self.cli("start", self.run, self.run / "plan.md", self.repo, "--python", launcher)[0], 0)
        lines = [line.strip() for line in self.brief(tid="T1").splitlines() if " gate " in line and "--tasks T1" in line]
        self.assertEqual(len(lines), 1)
        return lines[0], lines[0].partition(' "' + build.SCRIPT.as_posix())[0]

    def test_a_path_has_forward_slashes_and_quotes_only_around_a_space(self):
        self.small(build.block("T1"))
        plain, spaced = self.tmp / "python.exe", self.tmp / "my folder" / "python.exe"
        for path in (plain, spaced):
            path.parent.mkdir(exist_ok=True)
            path.write_text("", encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        quoted = f'"{plain.as_posix()}"'  # the folder of these tests has a space in its name
        self.assertEqual(self.shown(str(plain))[1], quoted)
        self.assertEqual(self.shown(str(spaced))[1], f'"{spaced.as_posix()}"')
        self.assertEqual(self.shown(os.path.join("my folder", "python.exe"))[1], f'"{spaced.as_posix()}"')
        self.assertEqual([self.shown(name)[1] for name in ("py -3", "python3")], ["py -3", "python3"])
        if " " not in sys.executable:
            path = Path(sys.executable)
            self.assertEqual(self.shown(str(path))[1], path.as_posix())
            self.assertEqual(self.shown(f"{path} -X utf8")[1], f"{path.as_posix()} -X utf8")

    @unittest.skipIf(" " in sys.executable, "PowerShell does not run a quoted path")
    def test_the_printed_command_works_in_every_shell(self):
        self.small(build.block("T1"))
        line = self.shown(str(Path(sys.executable)))[0]
        self.write("src/t1.py", "x = 1\n")
        self.run_in_every_shell(line, b'"passed": ["T1"]')
        self.assertEqual(len(self.ledger()), 1)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    @unittest.skipIf(" " in sys.executable, "PowerShell does not run a quoted path")
    def test_the_command_of_the_workflow_works_in_every_shell(self):
        self.small(build.block("T1"))
        args = {"plan": str(self.run / "plan.md"), "repo": str(self.repo), "run": str(self.run), "script": str(build.SCRIPT),
                "python": str(Path(sys.executable))}
        played = subprocess.run(["node", str(build.HARNESS), str(build.WORKFLOW), json.dumps({"args": args, "start": None})],
                                capture_output=True, check=True)
        prompt = json.loads(played.stdout)["calls"][0]["prompt"]
        self.run_in_every_shell(re.search(r"^Command: (.+)$", prompt, re.M)[1], b'"ok": true')

    def run_in_every_shell(self, line, expected):
        shells = {"cmd.exe": os.name == "nt" and line, "sh": os.name != "nt" and line}
        if powershell := shutil.which("powershell"):
            shells["PowerShell"] = [powershell, "-NoProfile", "-NonInteractive", "-Command", line]
        if bash := git_bash():
            shells["Git Bash"] = [bash, "-c", line]
        for name, command in shells.items():
            if command:
                with self.subTest(name):
                    out = subprocess.run(command, shell=isinstance(command, str), cwd=self.repo, capture_output=True, timeout=60,
                                         stdin=subprocess.DEVNULL)
                    self.assertEqual((out.returncode, expected in out.stdout), (0, True), out)


class Texts(unittest.TestCase):
    def test_the_briefs_say_when_to_start_the_gate_and_when_to_repeat_it(self):
        for name in ("implement", "fix"):
            text = (briefs.BRIEFS / f"{name}.md").read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertRegex(text, r"Read the result of your own test run first, then start the gate in a command of its own")
                self.assertRegex(text, r"may still be running, start the same command again: it waits for the first one and returns its result")


if __name__ == "__main__":
    unittest.main()
