"""Workspace safety on real Git trees, including paths with accents and spaces."""
from pathlib import Path
import os
import subprocess
import unittest

import test_build as build
import vafer_verify as verify

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule


class WorkspaceTests(build.RepoCase):
    def setUp(self):
        super().setUp()
        self.plan = self.tmp / "plan.md"
        self.plan.write_text(build.THREE, encoding="utf-8")

    def assert_denied(self, path):
        before = set(self.tmp.rglob("*"))
        code, out = self.cli("start", path, self.plan, self.repo)
        self.assertEqual(code, 2, out)
        with self.assertRaises(ValueError):
            verify.standalone(self.repo, path, "full", build.OK, 10)
        self.assertEqual(before, set(self.tmp.rglob("*")))
        self.assertEqual(build.git(self.repo, "branch", "--show-current"), "main")

    def test_refuse_output_paths_before_any_write(self):
        self.write("src/draft", "user data")
        for p in [self.repo, self.repo / "src", self.repo / ".git/test", self.tmp / "sibling",
                  self.run / "../other", self.repo / ".vafer/build"]:
            with self.subTest(path=p):
                self.assert_denied(p)
        self.assertIn("src/draft", build.git(self.repo, "status", "--porcelain", "-uall"))

    def test_link_and_junction_to_outside(self):
        target = self.tmp / "external"
        target.mkdir()
        self.run.parent.mkdir(parents=True)
        if os.name == "nt":
            subprocess.run(["cmd", "/d", "/c", "mklink", "/J", str(self.run), str(target)],
                           check=True, capture_output=True)
        else:
            self.run.symlink_to(target, target_is_directory=True)
        self.assert_denied(self.run)
        self.assertEqual(list(target.iterdir()), [])

    def test_dirty_refusal_does_not_create_metadata(self):
        self.write("draft", "user edit")
        self.assertEqual(self.cli("start", self.run, self.plan, self.repo)[0], 2)
        self.assertFalse(self.run.exists())

    def test_only_managed_outputs_are_ignored(self):
        output = self.repo / ".vafer/build/prior/targeted"
        self.assertEqual(verify.standalone(self.repo, output, "targeted", build.OK, 10)[0], 0)
        self.assertEqual(build.git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(self.start()[0], 0)
        self.write(".vafer/build/prior/targeted/my-note.md", "preserve")
        self.assertEqual(self.start()[0], 2)
        self.assertIn("my-note.md", build.git(self.repo, "status", "--porcelain", "-uall"))

    def test_do_not_hide_notes_or_replace_an_unknown_report(self):
        self.assertEqual(self.start()[0], 0)
        self.write(f"{self.run.relative_to(self.repo)}/logs/T1-personal.log", "preserve")
        self.assertIn("T1-personal.log", build.git(self.repo, "status", "--porcelain", "-uall"))
        path = self.repo / ".vafer/verify/other"
        path.mkdir(parents=True)
        (path / "verify.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            verify.standalone(self.repo, path, "full", build.OK, 10)
        self.assertEqual((path / "verify.json").read_text(), "{}")

    def test_unowned_standalone_logs_are_preserved(self):
        for scope in ("targeted", "full"):
            folder = self.repo / ".vafer/verify" / scope
            log = folder / "logs" / f"{scope}.log"
            log.parent.mkdir(parents=True)
            log.write_text("personal log", encoding="utf-8")
            with self.subTest(scope=scope), self.assertRaises(ValueError):
                verify.standalone(self.repo, folder, scope, build.OK, 10)
            self.assertEqual(log.read_text("utf-8"), "personal log")
            self.assertFalse((folder / ".gitignore").exists())
            self.assertFalse((folder / "verify.json").exists())

    def test_new_build_preserves_ignored_outputs_before_switching(self):
        log = self.run / "logs/T1.log"
        log.parent.mkdir(parents=True)
        log.write_text("personal log", encoding="utf-8")
        with (self.repo / ".git/info/exclude").open("a", encoding="utf-8") as f:
            f.write("\n/.vafer/\n")
        self.assertEqual(self.cli("start", self.run, self.plan, self.repo)[0], 2)
        self.assertEqual(build.git(self.repo, "branch", "--show-current"), "main")
        self.assertFalse((self.run / "run.json").exists())
        self.assertEqual(log.read_text("utf-8"), "personal log")

    def test_directory_is_not_a_file(self):
        (self.repo / "src").mkdir()
        code, out = self.start(build.plan(build.block("T1", files="src")))
        self.assertEqual((code, out["flags"][0]["kind"]), (1, "bad-path"))
        self.assertEqual(self.start(build.plan(build.block("T1", files="LICENSE")))[0], 0)
