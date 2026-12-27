from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import test_build as build
sys.path.insert(0, str(build.REPOSITORY / "skills/research/scripts"))
import vafer_assemble as assemble
import vafer_check as check


class LocalSources(unittest.TestCase):
    def test_local_and_web_sources_survive_then_export_without_private_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            build.git(repo, "init", "-q")
            run = repo / ".vafer/research/one"
            (run / "sections").mkdir(parents=True)
            url = "file:///C:/Users/example/private.txt"
            (run / "sections/s1.md").write_text(
                f"## Section\nFact [1, 2].\n## Sources\n[1] Private {url}\n[2] A https://example.org/a\n",
                encoding="utf-8")
            self.assertEqual(assemble.main(["build", str(run)]), 0)
            original = (run / "report.md").read_text(encoding="utf-8")
            self.assertEqual(check.parse_report(original)[1], {1: url, 2: "https://example.org/a"})
            self.assertEqual(assemble.main(["check", str(run)]), 0)
            self.assertEqual(assemble.main(["build", str(run), "--share"]), 0)
            self.assertEqual((run / "report.md").read_text(encoding="utf-8"), original)
            shared = (run / "share.md").read_text(encoding="utf-8")
            self.assertNotIn("private.txt", shared)
            self.assertIn("https://example.org/a", shared)
            self.assertEqual(build.git(repo, "status", "--porcelain", "-uall"), "")
            (run / "personal.md").write_text("user notes")
            self.assertIn("personal.md", build.git(repo, "status", "--porcelain", "-uall"))

    def project(self):
        """A throwaway git project and the folder that holds it."""
        tmp = Path(tempfile.mkdtemp(prefix="vafer research "))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        repo = tmp / "project"
        repo.mkdir()
        build.git(repo, "init", "-q")
        return tmp, repo

    def draft(self, run):
        (run / "sections").mkdir(parents=True)
        (run / "sections/s1.md").write_text("## Section\nFact [1].\n## Sources\n[1] A https://example.org/a\n",
                                            encoding="utf-8")

    def test_a_run_reached_through_an_alias_is_still_ignored_by_git(self):
        tmp, repo = self.project()
        spellings = {**{f"parent {k}": v / repo.name for k, v in build.aliases(self, tmp).items()},
                     **{f"project {k}": v for k, v in build.aliases(self, repo).items()}}
        for name, alias in spellings.items():
            with self.subTest(alias=name):
                run = Path(".vafer/research") / name.replace(" ", "-")
                self.draft(repo / run)
                self.assertEqual(assemble.main(["build", str(alias / run)]), 0)
                self.assertTrue((repo / run / ".gitignore").is_file())
                self.assertEqual(build.git(repo, "status", "--porcelain", "-uall"), "")

    def test_no_ignore_file_is_written_through_a_link_inside_the_project(self):
        tmp, repo = self.project()
        spellings = {"none": tmp, **build.aliases(self, tmp)}
        for place, inner in ((".vafer", "research/one"), (".vafer/research", "one"), (".vafer/research/one", "")):
            target = tmp / ("external-" + Path(place).name)
            self.draft(target / inner)
            link = repo / place
            link.parent.mkdir(parents=True, exist_ok=True)
            build.link_dir(link, target)
            try:
                for name, parent in spellings.items():
                    with self.subTest(link=place, alias=name):
                        assemble.ignore_research_outputs(parent / repo.name / ".vafer/research/one")
                        self.assertEqual(list(target.rglob(".gitignore")), [])
            finally:
                build.unlink_dir(link)
