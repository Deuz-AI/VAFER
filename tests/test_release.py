"""Public routing, names and cross-host behavior."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAMES = ("research", "deep-research", "brainstorm", "design", "plan", "build", "debug", "verify", "eval", "review", "finish")


class Release(unittest.TestCase):
    def test_release_and_skill_inventory(self):
        manifest = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertEqual(manifest["version"], market["plugins"][0]["version"])
        self.assertIn("**VAFER " + manifest["version"] + "**", readme)
        for skill in SKILL_NAMES:
            for path in ("AGENTS.md", "hooks/routing.md", "README.md"):
                self.assertIn("vafer:" + skill, (ROOT / path).read_text(encoding="utf-8"))
            self.assertTrue((ROOT / f"skills/{skill}/SKILL.md").is_file())

    def test_unique_localized_names_and_clear_starts(self):
        names = []
        for source in sorted((ROOT / "skills").glob("*/SKILL.md")):
            name = source.parent.name
            meta = (ROOT / ".agents/skills" / name / "agents/openai.yaml").read_text(encoding="utf-8")
            display = re.search(r'display_name: "(.+)"', meta)[1]
            self.assertTrue(display.startswith("VAFER · "), display)
            names.append(display)
        self.assertEqual(len(names), len(set(names)))
        for name in ("build", "eval", "deep-research", "brainstorm"):
            self.assertIn("language", (ROOT / f"skills/{name}/SKILL.md").read_text(encoding="utf-8"))
        for path in ("AGENTS.md", "hooks/routing.md", "skills/build/references/workspace.md"):
            text = (ROOT / path).read_text(encoding="utf-8").lower()
            self.assertIn("sibling", text)
            self.assertIn("worktree", text)
