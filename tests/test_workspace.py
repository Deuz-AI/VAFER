"""Workspace safety on real Git trees, including paths with accents and spaces."""
from pathlib import Path
import os
import subprocess
import unittest

import test_build as build
import vafer_verify as verify
from vafer_workspace import output_dir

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

    def test_build_works_when_the_project_is_reached_through_an_alias(self):
        for name, parent in build.aliases(self, self.tmp).items():
            with self.subTest(alias=name):
                repo = parent / self.repo.name
                run = repo / ".vafer/build" / name.replace(" ", "-")
                run.mkdir(parents=True)
                (run / "plan.md").write_text(build.THREE, encoding="utf-8")
                code, out = self.cli("start", run, run / "plan.md", repo)
                self.assertEqual(code, 0, out)
                self.assertEqual(out["run"], str(self.repo.resolve() / ".vafer/build" / run.name))
                self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")
                code, out = self.cli("status", run)
                self.assertNotEqual(code, 2, out)

    def test_standalone_verify_works_through_an_alias(self):
        for name, parent in build.aliases(self, self.tmp).items():
            with self.subTest(alias=name):
                folder = Path(".vafer/verify") / name.replace(" ", "-")
                repo = self.repo.resolve()
                code, out = verify.standalone(repo, parent / self.repo.name / folder, "full", build.OK, 10)
                self.assertEqual(code, 0, out)
                self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")
                # the real spelling names the same run, so its earlier log is recognised
                self.assertEqual(verify.standalone(repo, repo / folder, "full", build.OK, 10)[0], 0)

    def test_an_alias_of_the_project_folder_itself_is_accepted(self):
        for name, repo in build.aliases(self, self.repo).items():
            with self.subTest(alias=name):
                run = output_dir(self.repo, repo / ".vafer/build/one")
                self.assertEqual(str(run), str(self.repo.resolve() / ".vafer/build/one"))

    def test_an_alias_does_not_open_a_way_out_of_the_project(self):
        shape = "use a dedicated"
        (self.tmp / "sibling").mkdir()
        for name, parent in build.aliases(self, self.tmp).items():
            repo = parent / self.repo.name
            for path, reason in ((repo / ".vafer/build/../../../sibling", "parent traversal"),
                                 (parent / "sibling/.vafer/build/one", "inside this project"),
                                 (repo, "inside this project"), (repo / "src", shape), (repo / ".vafer/build", shape),
                                 (repo / ".vafer/research/one", shape), (repo / ".vafer/build/one/two/three", shape)):
                with self.subTest(alias=name, path=path):
                    self.assert_denied(path)
                    with self.assertRaisesRegex(ValueError, reason):
                        output_dir(self.repo, path, standalone=True)

    def test_links_at_or_below_the_metadata_folder_are_refused_through_an_alias(self):
        target = self.tmp / "external"
        (target / "build/one").mkdir(parents=True)
        (target / "one").mkdir()
        spellings = build.aliases(self, self.tmp)
        for place in (".vafer", ".vafer/build", ".vafer/build/one", ".vafer/build/one/logs"):
            link = self.repo / place
            link.parent.mkdir(parents=True, exist_ok=True)
            build.link_dir(link, target)
            try:
                for name, parent in spellings.items():
                    with self.subTest(link=place, alias=name):
                        run = parent / self.repo.name / ".vafer/build/one"
                        self.assert_denied(run)
                        with self.assertRaisesRegex(ValueError, "contains a link|linked entry"):
                            output_dir(self.repo, run)
            finally:
                build.unlink_dir(link)
        self.assertEqual({p.name for p in target.rglob("*")}, {"build", "one"})

    def test_a_link_back_to_the_project_is_not_taken_for_its_root(self):
        back = self.repo / ".vafer/build/back"
        back.parent.mkdir(parents=True)
        build.link_dir(back, self.repo)
        try:
            for name, parent in {"none": self.tmp, **build.aliases(self, self.tmp)}.items():
                with self.subTest(alias=name), self.assertRaisesRegex(ValueError, "use a dedicated"):
                    output_dir(self.repo, parent / self.repo.name / ".vafer/build/back/.vafer/build/one")
        finally:
            build.unlink_dir(back)

    def test_hard_linked_records_are_refused_through_an_alias(self):
        self.run.mkdir(parents=True)
        (self.tmp / "private").write_text("user data", encoding="utf-8")
        os.link(self.tmp / "private", self.run / "verify.json")
        for name, parent in build.aliases(self, self.tmp).items():
            with self.subTest(alias=name), self.assertRaisesRegex(ValueError, "linked entry"):
                output_dir(self.repo, parent / self.repo.name / ".vafer/build" / self.run.name)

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
        self.assertEqual(self.start()[0], 0)  # no change of the project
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

    def test_a_new_build_does_not_replace_a_card(self):
        self.write(f"{self.run.relative_to(self.repo).as_posix()}/card.md", "my notes")
        with (self.repo / ".git/info/exclude").open("a", encoding="utf-8") as f:
            f.write("\n/.vafer/\n")
        code, out = self.cli("start", self.run, self.plan, self.repo)
        self.assertEqual(code, 2)
        self.assertIn("card.md", out["error"])
        self.assertEqual((self.run / "card.md").read_text("utf-8"), "my notes")

    def test_directory_is_not_a_file(self):
        (self.repo / "src").mkdir()
        code, out = self.start(build.plan(build.block("T1", files="src")))
        self.assertEqual((code, out["flags"][0]["kind"]), (1, "bad-path"))
        self.assertEqual(self.start(build.plan(build.block("T1", files="LICENSE")))[0], 0)
