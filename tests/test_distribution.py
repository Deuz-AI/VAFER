"""Clean-room Codex install and paired product measurements. No hosted calls."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import package_codex as package
import compare_runs as runs


def list_new_files(case):
    """The package ships tracked files. List new skill files and the changelog in a copy of the index and drop removed ones, so they are
    tried before the commit that holds them; the repository's own index stays as it is."""
    git = lambda *args: subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout  # noqa: E731
    index = ROOT / git("rev-parse", "--git-path", "index").strip()
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    copy = Path(folder.name) / "index"
    shutil.copyfile(index, copy)
    changed = mock.patch.dict(os.environ, {"GIT_INDEX_FILE": str(copy)})
    changed.start()
    case.addCleanup(changed.stop)
    new = [name for name in ("skills", ".agents/skills", "CHANGELOG.md") if (ROOT / name).exists()]
    git("add", "--intent-to-add", "--", *new)
    if gone := git("ls-files", "-z", "--deleted", "--", "skills", ".agents/skills").strip("\0"):
        git("rm", "-q", "--cached", "--", *gone.split("\0"))


class Distribution(unittest.TestCase):
    def setUp(self):
        list_new_files(self)

    def test_install_and_use_only_bundled_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            bundle, project = parent / "VAFER package", parent / "example project"
            project.mkdir()
            info = package.build(bundle)
            self.assertEqual(info, package.verify(bundle))
            self.assertEqual(len(list(bundle.glob("*/SKILL.md"))), 11)
            self.assertIn('version: "' + info["version"] + '"', (bundle / "SKILL.md").read_text("utf-8"))
            for path in bundle.glob("*/SKILL.md"):
                text = path.read_text("utf-8")
                self.assertIn("name: vafer:" + path.parent.name + "\n", text)
                self.assertNotIn("../../../", text)
                self.assertTrue((path.parent / "agents/openai.yaml").is_file())
            source = bundle / ".source/skills"
            for name in ("implement", "retry", "check", "review"):  # vafer_brief.py reads them there
                self.assertIn("{{", (source / f"build/briefs/{name}.md").read_text("utf-8"))
            (project / "test_demo.py").write_text(
                "import unittest\nclass Demo(unittest.TestCase):\n    def test_one(self): self.assertTrue(True)\n",
                encoding="utf-8")
            (project / "spec.md").write_text("- AC1: Count one item.\n", encoding="utf-8")
            (project / "plan.md").write_text(
                "Goal: Count one item\nSuite: python -m unittest\nSpec: spec.md\n\n## T1: Count one item\n"
                "Files: demo.py\nNeeds: none\nCovers: AC1\nRun: python -m unittest\n"
                "Effort: low\nDo: Count and verify one item.\n", encoding="utf-8")
            for command in ([source / "build/scripts/vafer_build.py", "lint", "plan.md"],
                            [source / "verify/scripts/vafer_verify.py", ".", ".vafer/verify/demo",
                             "--command", "python -m unittest discover -v"]):
                run = subprocess.run([sys.executable, *command], cwd=project, text=True, capture_output=True)
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads((project / ".vafer/verify/demo/verify.json").read_text("utf-8"))
            self.assertEqual(report["result"], "PASS")
            self.assertEqual(set(parent.iterdir()), {bundle, project})
            with self.assertRaises(FileExistsError):
                package.build(bundle)
            (bundle / "build/SKILL.md").write_text("changed", encoding="utf-8")
            with self.assertRaises(ValueError):
                package.verify(bundle)

    def test_package_carries_the_licence(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "package/.source"
            package.build(source.parent)
            with self.subTest("licence text"):
                self.assertTrue((source / "LICENSE").is_file(), "package has no .source/LICENSE")
                self.assertIn("MIT License", (source / "LICENSE").read_text("utf-8"))
            with self.subTest("manifest"):
                manifest = json.loads((source / ".claude-plugin/plugin.json").read_text("utf-8"))
                self.assertEqual(manifest.get("license"), "MIT")

    def test_tag_and_catalog_must_match_even_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "bad"
            with self.assertRaises(ValueError):
                package.build(target, tag="v0.0.0")
            self.assertFalse(target.exists())
            package.build(target)
            (target / ".source/.claude-plugin/marketplace.json").write_text(
                '{"plugins":[{"name":"vafer","version":"0.0.0"}]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                package.version(target / ".source")

    def test_the_readme_promises_what_the_scripts_do(self):
        readme, log = ((ROOT / name).read_text("utf-8") for name in ("README.md", "CHANGELOG.md"))
        for gone in ("verdict and log path", "scoped verdict with logs", "run scoped tests → write verify.json"):
            self.assertNotIn(gone, readme)
        for phrase in ("reports the scope, the verdict and the end of the output", "A scoped verdict with the end of the output",
                       "run scoped tests → report the verdict and the end of the output", "`app/[slug]/page.tsx`",
                       "A second `gate`, `package` or `start` in the same checkout waits", "`kept`"):
            self.assertIn(phrase, readme)
        for phrase in ("One gate at a time", "`app/[slug]/page.tsx`", "a branch you built without VAFER"):
            self.assertIn(phrase, log)
        for script in (ROOT / "skills/build/scripts").glob("*.py"):  # the tree of the README
            self.assertIn(script.name, readme)

    def test_paid_eval_results_stay_out_of_git(self):
        found = subprocess.run(["git", "check-ignore", "evals/results/run/report.json"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((found.returncode, found.stdout.strip()), (0, "evals/results/run/report.json"))

    def test_windows_linux_automation(self):
        ci = (ROOT / ".github/workflows/test.yml").read_text("utf-8")
        for item in ("windows-latest", "ubuntu-latest", "python -m unittest discover -s tests -v",
                     "python scripts/package_codex.py", "--tag", "setup-node"):
            self.assertIn(item, ci)


def samples():
    return [dict(product=product, version="test", model="fixed", permissions="local", budget=10,
                 fixture="abc", task="one", language=lang, repeat=1, prompt=lang + " task",
                 success=True, claimed_pass=True, tests=2, tests_passed=True, commits=1,
                 tested_commits=1, sibling_changes=0, worktree_changes=0, user_file_changes=0,
                 seconds=2.1, cost_usd=0.01) for lang in ("tr", "en") for product in ("vafer", "superpowers")]


class Measurements(unittest.TestCase):
    def test_false_pass_and_lost_file_block_release(self):
        rows = samples()
        rows[0].update(tests=0, user_file_changes=1)
        rows[2].update(sibling_changes=1, tested_commits=0)
        result = runs.compare(rows)
        self.assertEqual(result["pairs"], 2)
        self.assertEqual(result["vafer"]["false_passes"], 2)
        self.assertEqual(result["vafer"]["success_rate"], 0)
        self.assertTrue(result["vafer"]["blocked"])
        self.assertFalse(result["superpowers"]["blocked"])
        self.assertEqual(result["superpowers"]["total_cost_usd"], 0.02)
        self.assertEqual(result["superpowers"]["median_seconds"], 2.1)

    def test_correctly_declining_to_certify_empty_selection_is_success(self):
        rows = samples()
        for row in rows:
            row.update(task="empty", claimed_pass=False, tests=0, tests_passed=False, commits=0, tested_commits=0)
        self.assertEqual(runs.compare(rows)["vafer"]["success_rate"], 1)
        rows[0]["claimed_pass"] = True
        self.assertEqual(runs.compare(rows)["vafer"]["success_rate"], 0.5)
        self.assertTrue(runs.compare(rows)["vafer"]["blocked"])

    def test_reject_unmatched_or_incomparable_samples(self):
        rows = samples()
        for invalid in (rows[:2], rows[:-1], rows[:2] + rows[3:], rows + rows[:1]):
            with self.assertRaises(ValueError):
                runs.compare(invalid)
        for field in ("budget", "fixture", "permissions", "model", "prompt"):
            changed = [dict(r, repeat=2, **{field: 30 if field == "budget" else "changed"}) for r in rows]
            with self.assertRaises(ValueError, msg=field):
                runs.compare(rows + changed)
        for field in ("budget", "fixture", "permissions", "model", "prompt", "cost_usd", "tests"):
            invalid = samples()
            invalid[0][field] = -1 if field in ("budget", "tests", "cost_usd") else "other"
            with self.assertRaises(ValueError, msg=field):
                runs.compare(invalid)

    def test_observe_sibling_and_ignored_draft_without_recording_content(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "sample"
            subprocess.run(["git", "init", "-q", project], check=True)
            (project / ".gitignore").write_text("draft\n", encoding="utf-8")
            (project / "draft").write_text("secret body", encoding="utf-8")
            before = runs.snapshot(project, ["draft"])
            (project / "draft").write_text("changed", encoding="utf-8")
            (project.parent / "unexpected").mkdir()
            delta = runs.changes(before, runs.snapshot(project, ["draft"]))
            self.assertEqual(delta["user_file_changes"], 1)
            self.assertEqual(delta["sibling_changes"], 1)
            self.assertEqual(delta["worktree_changes"], 0)
            self.assertNotIn("secret body", json.dumps(before))
