"""Offline checks for the repo-local Codex entry points."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADAPTERS = ROOT / ".agents" / "skills"


class CodexSkillTests(unittest.TestCase):
    def test_natural_language_routes_cover_the_project_skills(self):
        instructions = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        routes = re.findall(r"^\| [^|]+ \| vafer:([\w-]+) \|$", instructions, re.M)
        self.assertCountEqual(routes, [p.parent.name for p in ADAPTERS.glob("*/SKILL.md")])
        for phrase in ("vaferi kullan", "use vafer"):
            self.assertIn(phrase, instructions.lower())

    def test_every_source_has_a_resolvable_entry_point(self):
        source = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
        self.assertEqual({p.parent.name for p in ADAPTERS.glob("*/SKILL.md")}, source)
        for name in sorted(source):
            with self.subTest(name=name):
                folder = ADAPTERS / name
                skill = (folder / "SKILL.md").read_text(encoding="utf-8")
                front, body = skill.split("---\n", 2)[1:]
                self.assertEqual(re.search(r"^name: (.+)$", front, re.M)[1], name)
                self.assertTrue(re.search(r"^description: .+", front, re.M))
                links = re.findall(r"\]\(([^)#]+)(?:#[^)]+)?\)", body)
                targets = [(folder / link).resolve() for link in links]
                self.assertIn(ROOT / "skills" / name / "SKILL.md", targets)
                for path in targets:
                    self.assertTrue(path.is_relative_to(ROOT) and path.is_file(), path)

    def test_plan_and_build_name_no_option_or_step_that_is_gone(self):
        for folder in (ADAPTERS, ROOT / "skills"):
            for name in ("plan", "build"):
                text = (folder / name / "SKILL.md").read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"--width|\bwaves?\b|re-gate|adım", text), (folder, name))
        self.assertNotIn("estimates refer to Claude Workflow", (ADAPTERS / "plan/SKILL.md").read_text(encoding="utf-8"))
        self.assertNotIn("Waves", (ROOT / "skills/build/references/plan-format.md").read_text(encoding="utf-8"))

    def test_selector_prompts_address_the_expected_project_skill(self):
        prompts = list(ADAPTERS.glob("*/agents/openai.yaml"))
        self.assertGreater(len(prompts), 0)
        for meta in prompts:
            name = meta.parents[1].name
            text = meta.read_text(encoding="utf-8")
            self.assertIn(f'default_prompt: "$vafer:{name} ', text)
            self.assertIn('display_name: "VAFER ', text)
