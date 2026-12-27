"""Hygiene tests for skills/plan: frontmatter, budgets, the files and commands it names, the order of its handoff,
and the example plans it shows, which have to pass vafer_build.py lint with no flags."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_DIR = REPOSITORY / "skills" / "plan"
BUILD_SCRIPT = REPOSITORY / "skills" / "build" / "scripts" / "vafer_build.py"
ALLOWED_FRONTMATTER = {"name", "description", "license", "compatibility", "metadata"}
EMPHATIC = re.compile(r"\b(MUST|NEVER|ALWAYS|IMPORTANT|CRITICAL|REQUIRED)\b")
MAX_SKILL_WORDS = 650  # the build skill's fields each need a line; the worked example lives in references/
MAX_REFERENCE_WORDS = 600
MAX_DESCRIPTION_CHARS = 300


def split_skill() -> tuple[str, str]:
    _, frontmatter, body = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
    return frontmatter, body


def skill_texts() -> list[Path]:
    return [SKILL_DIR / "SKILL.md", *sorted((SKILL_DIR / "references").glob("*.md"))]


def lint(text: str) -> dict:
    """Run the real lint command on a plan, as the skill tells the session to."""
    with tempfile.TemporaryDirectory(prefix="vafer-plan-") as tmp:
        plan = Path(tmp) / "plan.md"
        plan.write_text(text, encoding="utf-8")
        spec = (SKILL_DIR / "references" / "example.md").read_text(encoding="utf-8").split("```")[0]
        (plan.parent / "spec.md").write_text(spec, encoding="utf-8")
        proc = subprocess.run([sys.executable, str(BUILD_SCRIPT), "lint", str(plan)], capture_output=True)
    return json.loads(proc.stdout.decode("utf-8"))


class PlanSkillTest(unittest.TestCase):
    def test_frontmatter(self):
        frontmatter = split_skill()[0]
        fields = {m[1]: m[2].strip() for m in re.finditer(r"^([A-Za-z][\w-]*):(.*)$", frontmatter, re.M)}
        self.assertLessEqual(set(fields), ALLOWED_FRONTMATTER)
        self.assertEqual(fields["name"], "plan")
        description = fields["description"]
        self.assertTrue(description.startswith("Use when "))
        self.assertLessEqual(len(description), MAX_DESCRIPTION_CHARS)
        for word in ("plan yaz", "planla", "uygulama planı", "Not for deciding what to build"):
            self.assertIn(word, description)
        self.assertIn("compatibility", fields)
        for part in ("suite: vafer", "module: plan", "version: 0.3.0"):
            self.assertIn(part, frontmatter)

    def test_body_is_short_and_plain(self):
        self.assertLessEqual(len(split_skill()[1].split()), MAX_SKILL_WORDS)
        for path in skill_texts():
            self.assertEqual(EMPHATIC.findall(path.read_text(encoding="utf-8")), [], path.name)
        for ref in sorted((SKILL_DIR / "references").glob("*.md")):
            self.assertLessEqual(len(ref.read_text(encoding="utf-8").split()), MAX_REFERENCE_WORDS, ref.name)

    def test_an_instruction_skill_starts_no_workflow(self):
        body = split_skill()[1]
        self.assertNotIn("Workflow(", body)
        self.assertNotIn("scriptPath", body)
        self.assertIn("Agent tool", body)  # the fresh reader is one subagent

    def test_skill_names_real_files_and_commands(self):
        body = split_skill()[1]
        named = re.findall(r"`?((?:\.\./build/)?(?:references|scripts)/[\w.-]+)", body)
        self.assertTrue(named)
        for rel in named:
            self.assertTrue((SKILL_DIR / rel).resolve().is_file(), rel)
        for ref in (SKILL_DIR / "references").glob("*.md"):
            self.assertIn(f"references/{ref.name}", body)
        self.assertIn('python "<this skill\'s folder>/../build/scripts/vafer_build.py" lint "<run>/plan.md"', body)
        for part in ("<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/plan.md", "`flags`", "`est_agents`",
                     "`est_minutes`", "spec.md", "`Spec:`", "four or more tasks", "at most three questions",
                     "12 tasks and 6 per wave"):
            self.assertIn(part, body)
        for field in ("Files:", "Needs:", "Produces", "Consumes", "Covers:", "Run:", "Proof: exempt: <reason>", "Do:", "Effort: high"):
            self.assertIn(f"`{field}", body)

    def test_fresh_reader_asks_the_four_questions(self):
        body = split_skill()[1]
        reader = next(p for p in body.split("\n\n") if p.startswith("For four or more tasks"))
        for part in ("no task covers", "own block", "pass without the work", "names that differ"):
            self.assertIn(part, reader)

    def test_handoff_comes_before_the_build(self):
        body = split_skill()[1]
        handoff = body.index("Ask the user to read the plan")
        starts = [m.start() for m in re.finditer(r"\b[Ss]tart\w*\s+`vafer:build`", body)]
        self.assertTrue(starts)
        self.assertTrue(all(handoff < s for s in starts), starts)
        self.assertLess(body.index("## Check"), body.index("## Hand off"))
        self.assertIn("Only after a yes", body)
        self.assertIn("6 görev · 6 adım · 14 ajan · ~35 dk", body)

    def test_example_plans_lint_clean(self):
        plans = 0
        for path in skill_texts():
            for block in re.findall(r"```\w*\n(.*?)```", path.read_text(encoding="utf-8"), re.S):
                if not re.search(r"^Goal:", block, re.M):
                    continue  # a single task shown on its own, not a plan
                plans += 1
                result = lint(block)
                with self.subTest(path=path.name):
                    self.assertEqual(result["flags"], [])
                    self.assertEqual(Path(result["spec"]).name, "spec.md")
                    self.assertEqual(result["criteria"], ["AC1", "AC2", "AC3"])
                    self.assertEqual([t["covers"] for t in result["tasks"]], [["AC1"], ["AC2"], ["AC3"]])
                    self.assertEqual(len(result["tasks"][2]["consumes"]), 2)
                    self.assertGreater(len(result["waves"][0]), 1)  # the example shows a parallel wave
        self.assertGreaterEqual(plans, 1)


if __name__ == "__main__":
    unittest.main()
