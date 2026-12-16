from pathlib import Path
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
