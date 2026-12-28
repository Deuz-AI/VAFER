import json
import unittest

import test_build as build

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule


class DeliverySafety(build.RepoCase):
    def test_no_third_attempt_duplicate_or_commit_on_replay(self):
        self.start()
        self.write("src/t1.py", "a=1")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1,T1")[0], 2)
        for _ in range(2):
            self.assertEqual(self.cli("gate", self.run, "--tasks", "T1", "--blocked", "T1")[0], 1)
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 2)
        self.assertEqual(len(self.ledger()), 2)
        self.assertEqual(self.cli("status", self.run)[1]["parked"], ["T1"])

    def test_clean_replay_is_idempotent_and_replay_with_edits_refuses(self):
        self.start()
        self.write("src/t1.py", "a=1")
        gate = lambda: self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(gate()[0], 0)
        self.assertEqual(gate()[0], 0)
        self.write("src/t1.py", "a=2")
        self.assertEqual(gate()[0], 2)
        self.assertEqual(len(self.ledger()), 1)

    def test_shared_edits_cannot_make_a_task_pass(self):
        run = 'python -c "import pathlib; assert pathlib.Path(\'setting\').read_text()==\'on\'"'
        self.start(build.plan(build.block("T1", run=run), build.block("T2", files="setting")))
        self.write("src/t1.py", "a=1")
        self.write("setting", "on")
        for ids in ("T1", "T1,T2"):
            self.assertEqual(self.cli("gate", self.run, "--tasks", ids)[0], 2)
        self.assertFalse((self.run / "ledger.jsonl").exists())
        self.assertEqual(build.git(self.repo, "rev-list", "--count", "HEAD"), "1")

    def test_test_cannot_rewrite_the_payload(self):
        run = 'python -c "from pathlib import Path; Path(\'src/t1.py\').write_text(\'changed\')"'
        self.start(build.plan(build.block("T1", run=run)))
        self.write("src/t1.py", "before")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 2)
        self.assertEqual(build.git(self.repo, "rev-list", "--count", "HEAD"), "1")

    def test_critical_task_requires_independent_review_bound_to_commit(self):
        run = "python -c \"import os; assert os.path.exists('src/t1.py')\""
        text = build.plan(build.block("T1", run=run, proof=None, effort="low")).replace("Do:", "Risk: high\nDo:")
        self.assertEqual(self.start(text)[0], 0)
        self.write("src/t1.py", "a=1")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        head = self.cli("package", self.run)[1]["head"]
        (self.run / "review.json").write_text(json.dumps({"head":head,"findings":[]}))
        status = lambda: self.cli("status", self.run)[1]
        self.assertEqual(status()["pending_reviews"], ["T1"])
        self.assertEqual(status()["result"], "INCOMPLETE")
        self.assertEqual(self.start(text)[1]["pending_reviews"], ["T1"])
        review = dict(commit=head, task="T1", reviewer="other", independent=True, met=True,
                      evidence="Reviewed assertions and scope", red="expected failure observed")
        review_file = self.run / "logs/T1-review.json"
        review_file.write_text(json.dumps(review))
        red = self.run / "logs/T1-removed.log"
        self.assertIn("AssertionError", red.read_text(encoding="utf-8"))
        red.unlink()
        self.assertEqual(status()["result"], "INCOMPLETE")
        red.write_text("  \n")
        self.assertEqual(status()["result"], "INCOMPLETE")
        red.write_text("expected failure observed")
        for update in [dict(independent=False), dict(reviewer=""), dict(commit="old"), dict(red=""), {}]:
            review_file.write_text(json.dumps({**review, **update}))
            self.assertEqual(status()["result"], "INCOMPLETE" if update else "PASS")
        (self.run / "logs/T1.log").write_text("")
        self.assertEqual(status()["result"], "INCOMPLETE")

    def test_parked_owner_blocks_another_task_on_the_same_file(self):
        self.start(build.plan(build.block("T1"), build.block("T2", files="src/t1.py")))
        self.write("src/t1.py", "partial")
        for _ in range(2):
            self.cli("gate", self.run, "--tasks", "T1", "--blocked", "T1")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T2")[0], 2)

    def test_rewriting_commit_hook_cannot_earn_a_pass(self):
        run = "python -c \"assert open('src/t1.py').read() == 'before'\""
        self.start(build.plan(build.block("T1", run=run)))
        hook = self.repo / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho changed > src/t1.py\ngit add src/t1.py\n", newline="\n")
        hook.chmod(0o755)
        self.write("src/t1.py", "before")
        self.assertNotEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        self.assertEqual(self.cli("status", self.run)[1]["done"], [])

    def test_doctor_and_finish_are_read_only(self):
        self.start()
        self.write("private-note.txt", "DO_NOT_RECORD_THIS")
        self.write(".gitignore", "cache/\n")
        self.write("cache/personal", "ignored secret")
        before = {p: p.read_bytes() for p in self.run.rglob("*") if p.is_file()}
        for cmd in ("doctor", "finish"):
            code, out = self.cli(cmd, self.run)
            self.assertEqual(code, 0, out)
            self.assertIn("private-note.txt", out["dirty"])
            self.assertTrue(any(x.startswith("cache") for x in out["ignored"]))
            self.assertEqual(out["events"][0]["action"], "start")
            self.assertEqual(out["workspace"], "in-place")
            self.assertNotIn("DO_NOT_RECORD_THIS", json.dumps(out))
            self.assertEqual(before, {p:p.read_bytes() for p in self.run.rglob("*") if p.is_file()})
            self.assertTrue((self.repo / "cache/personal").is_file())
