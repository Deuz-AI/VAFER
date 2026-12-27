"""A high-risk task that its independent review rejects is open again, once, in the script and in the workflow."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import unittest

import test_brief
import test_build as build

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
RUN = "python tests/test_t1.py"
TEST = "import runpy\nx = runpy.run_path('src/t1.py')['x']\nprint('x is', x)\nassert x == {}\n"
EVIDENCE = "src/t1.py:1 sets 1,\nand nothing asserts the limit"
FOUND = "src/t1.py:1 sets 1, and nothing asserts the limit"
AGAIN = "src/t1.py:1 still ignores the limit"
RISKY = build.block("T1", "Set x", files="src/t1.py, tests/test_t1.py", run=RUN, proof=None).replace("\nDo:", "\nRisk: high\nDo:")
OTHER = build.block("T2", "Write docs")
PLAN = build.plan(RISKY, OTHER, header=f"Goal: Try it.\nSuite: {build.OK}")


def version(number, expected=None):
    return {"src/t1.py": f"x = {number}\n", "tests/test_t1.py": TEST.format(number if expected is None else expected)}


class RejectedCase(test_brief.BriefCase):
    def before(self):
        """The project had an earlier x, so the test of the first version fails on an assertion without it."""
        self.write("src/t1.py", "x = 0\n")
        build.git(self.repo, "add", "src/t1.py")
        build.git(self.repo, "commit", "-q", "-m", "before")

    def put(self, files):
        for name, text in files.items():
            self.write(name, text)

    def build_version(self, number):
        self.put(version(number))
        code, out = self.gate()
        self.assertEqual((code, out.get("passed")), (0, ["T1"]), out)
        return out["results"][0]["commit"]

    def judge(self, commit, met, evidence=EVIDENCE, /, **more):
        record = {"task": "T1", "commit": commit, "reviewer": "other", "independent": True, "met": met,
                  "red": "AssertionError", "evidence": evidence, **more}
        (self.run / "logs/T1-review.json").write_text(json.dumps(record), encoding="utf-8")

    def status(self):
        return self.cli("status", self.run)[1]

    def resume(self):
        code, out = self.cli("start", self.run, self.run / "plan.md", self.repo)
        self.assertEqual(code, 0, out)
        return out


class ScriptTest(RejectedCase):
    def rejected(self):
        """A run whose T1 is committed and rejected."""
        self.before()
        self.new = self.small(RISKY, OTHER)
        self.first = self.build_version(1)
        self.judge(self.first, False)

    def twice(self):
        self.rejected()
        self.second = self.build_version(2)

    def finish(self):
        """Build T2 and review the branch without a finding."""
        self.build_one("T2", "src/t2.py")
        head = self.cli("package", self.run)[1]["head"]
        (self.run / "review.json").write_text(json.dumps({"head": head, "findings": [], "declined": []}), encoding="utf-8")
        return self.cli("status", self.run)

    def test_the_task_is_open_again_and_every_command_says_so(self):
        self.rejected()
        out = self.status()
        self.assertEqual((out["result"], out["done"], out["pending_reviews"]), ("INCOMPLETE", [], []))
        self.assertEqual(out.get("rejected"), {"T1": [{"commit": self.first, "evidence": FOUND}]})
        self.assertIn(f"the independent review rejects T1: {self.first[:7]} {FOUND}", out["reasons"])
        self.assertIn("0/2 tasks done (2 skipped, 1 rejected)", out["line"])
        self.assertEqual(out["unrecorded"], [])
        card = (self.run / "card.md").read_text(encoding="utf-8")
        self.assertIn("| none | T1 Set x | its review rejected the first version |", card)
        self.assertIn(FOUND, card)
        out = self.resume()
        self.assertEqual(([t["id"] for t in out["tasks"]], out["done"], out["pending_reviews"]), (["T1", "T2"], [], []))
        self.assertEqual((out["est_agents"], out["est_minutes"]), (self.new["est_agents"], self.new["est_minutes"]))
        self.assertEqual((out["rejected"], out["waiting"]), (["T1"], []))
        text = self.brief(tid="T1")
        for part in ("\n## The review sent this task back\n", f"committed as {self.first}.", f"rejected it: {FOUND}\n"):
            self.assertIn(part, text)
        for part in ("second and last attempt", "The first one failed", "Its log is", "{{", "\n\n\n"):
            self.assertNotIn(part, text)

    def test_nothing_else_is_built_until_it_has_a_new_version(self):
        self.rejected()
        self.assertIn("T1 was rejected by its review", self.refused("implement", "--task", "T2"))
        self.assertIn("rejected", self.refused("check", "--task", "T1"))
        self.write("src/t2.py", "x = 1\n")
        code, out = self.gate("T2")
        self.assertEqual((code, "T1 was rejected by its review" in out["error"]), (2, True), out)
        (self.repo / "src/t2.py").unlink()
        self.assertEqual(len(self.ledger()), 1)

    def test_a_second_version_and_its_review_lead_to_a_pass(self):
        self.rejected()
        self.put(version(2))
        self.assertEqual(self.resume()["unfinished"], ["src/t1.py", "tests/test_t1.py"])  # a run that was cut off goes on
        second = self.build_version(2)
        entry = self.ledger()[-1]
        self.assertEqual((entry["proof"]["result"], entry["rejected"]), ("proven", {"commit": self.first, "evidence": FOUND}))
        self.assertIn("x is 1\n", (self.run / "logs/T1-removed.log").read_text(encoding="utf-8").replace("\r\n", "\n"))
        out = self.status()  # the review that is there judges the first version
        self.assertEqual((out["done"], out["pending_reviews"], out["rejected"]), (["T1"], ["T1"], {}))
        self.assertIn("independent task review required: T1", out["reasons"])
        self.assertIn("review required: T1", self.refused("implement", "--task", "T2"))
        out = self.resume()
        self.assertEqual(([t["id"] for t in out["tasks"]], out["pending_reviews"], out["rejected"]), (["T2"], ["T1"], ["T1"]))
        self.assertEqual(out["waiting"], [{"id": "T1", "title": "Set x", "files": ["src/t1.py", "tests/test_t1.py"], "needs": [],
                                           "risk": "high", "effort": "medium"}])
        self.judge(second, True)
        code, out = self.finish()
        self.assertEqual((code, out["result"], out["done"], out["rejected"]), (0, "PASS", ["T1", "T2"], {}), out["reasons"])
        self.assertEqual((out["commits"], out["unrecorded"], out["proof"]["proven"]), (3, [], ["T1"]))

    def test_the_second_check_sees_both_commits_and_the_first_verdict(self):
        self.rejected()
        self.assertNotEqual(self.first, second := self.build_version(2))
        for _ in range(2):
            text = self.brief("check", "T1")
            for part in (f"\nCommit: {second}\n", f"`git show {self.first}`", f"`git show {second}`", f"The first review found: {FOUND}\n"):
                self.assertIn(part, text)
            self.judge(second, False, AGAIN)  # the first verdict is known after its file is gone

    def test_the_first_check_speaks_of_one_version(self):
        self.before()
        self.small(RISKY, OTHER)
        self.build_version(1)
        text = self.brief("check", "T1")
        self.assertNotIn("first review", text)
        self.assertNotIn("{{", text)

    def test_a_second_rejection_is_the_end(self):
        self.twice()
        self.judge(self.second, False, AGAIN)
        both = [{"commit": self.first, "evidence": FOUND}, {"commit": self.second, "evidence": AGAIN}]
        out = self.status()
        self.assertEqual((out["result"], out["done"], out["pending_reviews"], out["rejected"]),
                         ("INCOMPLETE", ["T1"], ["T1"], {"T1": both}))
        reason = next(x for x in out["reasons"] if "T1" in x)
        for part in ("both versions", "logs/T1-review.json", self.first[:7], FOUND, self.second[:7], AGAIN):
            self.assertIn(part, reason)
        error = self.refused("implement", "--task", "T1")
        self.assertIn("both versions of T1", error)
        self.assertNotIn("is done", error)  # an agent takes that for a pass
        self.assertIn("T1", self.refused("implement", "--task", "T2"))
        out = self.resume()
        self.assertEqual(([t["id"] for t in out["tasks"]], out["pending_reviews"], out["rejected"]), (["T2"], ["T1"], ["T1"]))
        self.write("src/t1.py", "x = 3\n")
        self.assertEqual(self.gate()[0], 2)
        self.assertEqual(len(self.ledger()), 2)

    def test_two_failed_attempts_park_the_new_edits_alone(self):
        self.rejected()
        self.put(version(2, 5))
        code, out = self.gate()
        self.assertEqual((code, out["results"][0].get("final")), (1, None), out)
        text = self.brief(tid="T1")
        for part in ("## This is the second and last attempt\n", "The first one failed: exit 1\n", f"rejected it: {FOUND}\n"):
            self.assertIn(part, text)
        out = self.resume()
        self.assertEqual((out["retrying"], out["rejected"], out["unfinished"]), (["T1"], ["T1"], ["src/t1.py", "tests/test_t1.py"]))
        code, out = self.gate()
        self.assertEqual((code, out["results"][0].get("final"), out["stray"]), (1, True, []), out)
        self.assertEqual(((self.repo / "src/t1.py").read_text(encoding="utf-8"), self.dirty()), ("x = 1\n", ""))
        self.assertIn("+x = 2", (self.run / "logs/T1-parked.patch").read_text(encoding="utf-8"))
        self.assertEqual(build.git(self.repo, "rev-parse", "HEAD"), self.first)
        out = self.status()
        self.assertEqual((out["result"], out["parked"], out["unrecorded"]), ("FAIL", ["T1"], []))
        self.assertEqual(out["rejected"], {"T1": [{"commit": self.first, "evidence": FOUND}]})
        self.assertIn("retry limit", self.refused("implement", "--task", "T1"))
        self.build_one("T2", "src/t2.py")  # like after any parked task

    def test_a_later_review_that_accepts_the_commit_closes_the_task(self):
        for attempts in range(3):  # also after attempts that failed
            with self.subTest(attempts=attempts):
                if not attempts:
                    self.rejected()
                    self.assertEqual(self.status()["done"], [])
                else:
                    self.judge(self.first, False)
                    self.assertEqual(self.cli("gate", self.run, "--blocked", "T1")[0], 1)
                    self.assertEqual(self.status()["done"], [])
                self.judge(self.first, True)
                out = self.status()
                self.assertEqual((out["done"], out["failed"], out["parked"], out["pending_reviews"], out["rejected"]),
                                 (["T1"], [], [], [], {}))
                self.assertEqual((out["proof"]["proven"], self.first[:7] in (self.run / "card.md").read_text(encoding="utf-8")), (["T1"], True))
                self.assertIn(f"T1 is done, commit {self.first[:7]}", self.refused("implement", "--task", "T1"))
                code, out = self.gate()
                self.assertEqual((code, out["results"][0]["commit"]), (0, self.first))
        code, out = self.finish()
        self.assertEqual((code, out["result"]), (0, "PASS"), out["reasons"])

    def test_better_tests_alone_are_exempt(self):
        self.rejected()
        self.write("tests/test_t1.py", TEST.format(1) + "assert x < 9\n")
        code, out = self.gate()
        self.assertEqual((code, out["results"][0].get("proof")), (0, {"result": "exempt", "reason": "only tests changed"}), out)
        self.assertIn("because: only tests changed\n", self.brief("check", "T1"))

    def test_a_file_that_rejects_nothing_opens_nothing(self):
        self.before()
        self.small(RISKY, OTHER)
        first, path = self.build_version(1), self.run / "logs/T1-review.json"
        cases = {"another commit": dict(commit="0" * 40), "no word": dict(met=None), "a string": dict(met="false"),
                 "another task": dict(task="T2"), "its author": dict(reviewer="self"), "no reader": dict(independent=False)}
        for name, more in {**cases, "damaged": None, "a list": None}.items():
            with self.subTest(name):
                self.judge(first, False, **(more or {}))
                if more is None:
                    path.write_text("[1]" if name == "a list" else path.read_text(encoding="utf-8")[:-9], encoding="utf-8")
                out = self.status()
                self.assertEqual((out["done"], out["pending_reviews"], out["rejected"]), (["T1"], ["T1"], {}))
                self.assertIn("T1 is done", self.refused("implement", "--task", "T1"))
                self.assertIn("review required: T1", self.refused("implement", "--task", "T2"))
        self.judge(first, False, evidence="")
        self.assertEqual(self.status()["rejected"], {"T1": [{"commit": first, "evidence": "the review gives no evidence"}]})

    def test_it_comes_before_an_earlier_task_that_is_not_built_yet(self):
        self.before()
        late = RISKY.replace("## T1", "## T2")
        self.small(build.block("T1", files="src/other.py"), late)
        self.put(version(1))
        self.assertEqual(self.gate("T2")[0], 0)
        self.judge(self.ledger()[-1]["commit"], False)
        path = self.run / "logs/T1-review.json"
        path.with_name("T2-review.json").write_text(path.read_text(encoding="utf-8").replace('"T1"', '"T2"'), encoding="utf-8")
        self.put(version(2))
        out = self.resume()
        self.assertEqual(([t["id"] for t in out["tasks"]], out["unfinished"]), (["T2", "T1"], ["src/t1.py", "tests/test_t1.py"]))
        self.assertEqual(self.gate("T2")[0], 0)


START, ARGS, COMMAND = build.START, build.ARGS, build.COMMAND
HIGH = build.started(build.THREE.replace("Do: Write it.", "Risk: high\nDo: Write it.", 1))
SENT_BACK = ["start", "impl:T1", "check:T1", "redo:T1", "check:T1"]


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class WorkflowTest(unittest.TestCase):
    play, labels = build.WorkflowTest.play, build.WorkflowTest.labels

    def test_one_rejection_costs_a_new_version_and_a_new_check(self):
        played = self.play(start=HIGH, rejects={"T1": 1})
        self.assertEqual(self.labels(played), [*SENT_BACK, "impl:T2", "impl:T3", "review"])
        result = played["result"]
        self.assertEqual((result["ok"], result["result"], result["done"], result["agents"]), (True, "PASS", ["T1", "T2", "T3"], 8))
        first, again = played["calls"][1], played["calls"][3]
        self.assertEqual((again["prompt"], again["effort"], again["phase"]), (first["prompt"], "high", "Repair failed checks"))
        self.assertEqual([r["task"] for r in result["rulings"]], ["T1", "T1", "T2", "T3"])

    def test_every_label_is_its_own(self):
        for language in ("English", "Türkçe"):
            played = self.play(start=HIGH, args={**ARGS, "language": language}, rejects={"T1": 1}, none=["impl:T1", "redo:T1"])
            self.assertEqual(self.labels(played), ["start", "impl:T1", "record:T1", "fix:T1", "check:T1", "redo:T1", "record:T1", "redo:T1",
                                                   "record:T1", "impl:T2", "review"])
            self.assertEqual(len({c["display"] for c in played["calls"]}), len(played["calls"]), [c["display"] for c in played["calls"]])

    def test_a_second_rejection_stops_with_the_reason(self):
        played = self.play(start=HIGH, rejects={"T1": 2})
        self.assertEqual(self.labels(played), SENT_BACK)
        result = played["result"]
        self.assertEqual((result["ok"], result["workflow_ok"], result["result"], result["done"]), (False, False, "INCOMPLETE", ["T1"]))
        for part in ("rejected T1 twice", "C:/r/run/logs/T1-review.json", "T1 lacks point 2"):
            self.assertIn(part, result["error"])

    def test_the_new_version_has_two_attempts(self):
        played = self.play(start=HIGH, rejects={"T1": 1}, redoFails={"T1": 1})
        self.assertEqual(self.labels(played), [*SENT_BACK[:4], "redo:T1", "check:T1", "impl:T2", "impl:T3", "review"])
        self.assertTrue(played["result"]["ok"])
        played = self.play(start=HIGH, rejects={"T1": 1}, redoFails={"T1": 2})
        self.assertEqual(self.labels(played), [*SENT_BACK[:4], "redo:T1", "impl:T2", "review"])
        result = played["result"]
        self.assertEqual((result["done"], result["parked"], result["skipped"], result["result"]), (["T2"], ["T1"], ["T3"], "FAIL"))

    def test_a_resume_where_only_the_check_was_missing(self):
        start = {**HIGH, "done": ["T1"], "tasks": HIGH["tasks"][1:], "pending_reviews": ["T1"], "waiting": HIGH["tasks"][:1], "rejected": []}
        played = self.play(start=start, rejects={"T1": 1})
        self.assertEqual(self.labels(played), ["start", "check:T1", "redo:T1", "check:T1", "impl:T2", "impl:T3", "review"])
        self.assertEqual((played["result"]["ok"], played["result"]["done"]), (True, ["T1", "T2", "T3"]))
        self.assertIn("Write greet", played["calls"][2]["display"])
        shared = [{**HIGH["tasks"][1], "files": ["SRC/t1.py"]}]  # the parked task keeps its files
        played = self.play(start={**start, "tasks": shared}, rejects={"T1": 1}, redoFails={"T1": 2})
        self.assertEqual(self.labels(played), ["start", "check:T1", "redo:T1", "redo:T1"])
        self.assertEqual((played["result"]["parked"], played["result"]["skipped"], played["result"]["done"]), (["T1"], ["T2"], []))

    def test_a_resume_knows_that_the_task_was_sent_back_before(self):
        waiting = {**HIGH, "done": ["T1"], "tasks": HIGH["tasks"][1:], "pending_reviews": ["T1"], "waiting": HIGH["tasks"][:1], "rejected": ["T1"]}
        played = self.play(start=waiting, rejects={"T1": 1})
        self.assertEqual((self.labels(played), played["result"]["result"]), (["start", "check:T1"], "INCOMPLETE"))
        played = self.play(start={**HIGH, "rejected": ["T1"]}, rejects={"T1": 1})  # the new version was not built yet
        self.assertEqual((self.labels(played), played["result"]["result"]), (["start", "redo:T1", "check:T1"], "INCOMPLETE"))
        self.assertIn("rejected T1 twice", played["result"]["error"])

    def test_a_check_without_a_verdict_sends_nothing_back(self):
        for scenario, word in (({"fail": ["check:T1"]}, "review required for T1"),
                               ({"refused": {"check:T1": "HEAD is detached"}}, "HEAD is detached")):
            played = self.play(start=HIGH, **scenario)
            self.assertEqual((self.labels(played), played["result"]["result"]), (["start", "impl:T1", "check:T1"], "INCOMPLETE"))
            self.assertIn(word, played["result"]["error"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class IntegrationTest(RejectedCase):
    """The workflow with the real script."""
    play = build.IntegrationTest.play
    EDITS = {"T1": [version(1), version(2)], "T2": [{"src/t2.py": "x = 1\n"}]}

    def test_rejected_once_then_accepted(self):
        self.before()
        played, labels, result = self.play(PLAN, self.EDITS, rejects={"T1": 1})
        self.assertEqual(labels, [*SENT_BACK, "impl:T2", "review"], played["logs"])
        self.assertEqual((result["ok"], result["result"]), (True, "PASS"), result)
        self.assertEqual([(e["task"], e["status"]) for e in self.ledger()], [("T1", "pass"), ("T1", "pass"), ("T2", "pass")])
        first = self.ledger()[0]["commit"]
        self.assertIn(f"committed as {first}.", played["calls"][3]["brief"])
        self.assertIn("rejected it: T1 lacks point 1\n", played["calls"][3]["brief"])
        self.assertIn(f"`git show {first}`", played["calls"][4]["brief"])
        self.assertEqual((self.status()["result"], self.dirty()), ("PASS", ""))

    def test_rejected_twice(self):
        self.before()
        played, labels, result = self.play(PLAN, self.EDITS, rejects={"T1": 2})
        self.assertEqual((labels, result["result"]), (SENT_BACK, "INCOMPLETE"), played["logs"])
        self.assertIn("T1 lacks point 2", result["error"])
        out = self.status()
        self.assertEqual((out["result"], [x["evidence"] for x in out["rejected"]["T1"]]), ("INCOMPLETE", ["T1 lacks point 1", "T1 lacks point 2"]))

    def test_a_resume_where_only_the_check_was_missing(self):
        self.before()
        self.small(RISKY, OTHER)
        self.build_version(1)
        edits = {**self.EDITS, "T1": [version(2)]}
        played, labels, result = self.play(PLAN, edits, rejects={"T1": 1})
        self.assertEqual(labels, ["start", "check:T1", "redo:T1", "check:T1", "impl:T2", "review"], played["logs"])
        self.assertEqual((result["ok"], result["result"], result["done"]), (True, "PASS", ["T1", "T2"]), result)


class TextTest(unittest.TestCase):
    def test_the_build_skill_names_the_way_back(self):
        text = (build.SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        step = next(line for line in text.splitlines() if line.startswith("3. After each high-risk task"))
        for part in ('met false, follow `brief "<run>" implement --task T1` again', "a new subagent for the check",
                     "After a second met false stop and show both reviews"):
            self.assertIn(part, step)

    def test_the_other_texts_say_the_same(self):
        for name in (".agents/skills/build/SKILL.md", "README.md", "CHANGELOG.md"):
            text = (build.REPOSITORY / name).read_text(encoding="utf-8")
            self.assertTrue(re.search(r"high-risk task[^\n]*reject[^\n]*\bonce\b", text), name)


if __name__ == "__main__":
    unittest.main()
