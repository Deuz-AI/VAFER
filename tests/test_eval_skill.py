"""Hygiene tests for skills/eval/SKILL.md and its budgets, and one offline end-to-end run of prep, mark and score."""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_DIR = REPOSITORY / "skills" / "eval"
SCRIPT = SKILL_DIR / "scripts" / "vafer_eval.py"
WORKFLOW = SKILL_DIR / "workflows" / "eval.js"
EXAMPLE = SKILL_DIR / "examples" / "judge-ties"
ALLOWED_FRONTMATTER = {"name", "description", "license", "compatibility", "metadata"}
EMPHATIC = re.compile(r"\b(MUST|NEVER|ALWAYS|IMPORTANT|CRITICAL|REQUIRED)\b")
MAX_SKILL_WORDS = 600  # 0.2 adds the judge metric and its pairs step to the text
MAX_DESCRIPTION_CHARS = 450
MAX_SCRIPT_LINES = 540  # 0.3 adds the test against the control and the brief placeholders
MAX_WORKFLOW_LINES = 200
STDLIB = set(sys.stdlib_module_names) | {"__future__"}


def split_skill() -> tuple[str, str]:
    _, frontmatter, body = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
    return frontmatter, body


def run_cmd(*argv) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, *map(str, argv)], capture_output=True)
    return proc.returncode, json.loads(proc.stdout.decode("utf-8").splitlines()[0])  # a start prints the task after


class SkillHygieneTest(unittest.TestCase):
    def test_frontmatter(self):
        frontmatter = split_skill()[0]
        fields = {m[1]: m[2].strip() for m in re.finditer(r"^([A-Za-z][\w-]*):(.*)$", frontmatter, re.M)}
        self.assertLessEqual(set(fields), ALLOWED_FRONTMATTER)
        self.assertEqual(fields["name"], "eval")
        self.assertLessEqual(len(fields["description"]), MAX_DESCRIPTION_CHARS)
        self.assertTrue(fields["description"].startswith("Use when "))  # the situation first, as in every skill
        self.assertIn("prompt A/B", fields["description"])
        for part in ("suite: vafer", "module: eval", "version: 0.3.2"):
            self.assertIn(part, frontmatter)

    def test_body_is_short_and_plain(self):
        body = split_skill()[1]
        self.assertLessEqual(len(body.split()), MAX_SKILL_WORDS)
        for path in (SKILL_DIR / "SKILL.md", WORKFLOW):  # as in test_build; the script's REQUIRED is a constant name
            self.assertEqual(EMPHATIC.findall(path.read_text(encoding="utf-8")), [], path.name)

    def test_skill_names_real_files_and_commands(self):
        body = split_skill()[1]
        named = re.findall(r"\b((?:scripts|workflows|examples)/[\w./-]*[\w-])", body)
        self.assertTrue(named)
        for rel in named:
            self.assertTrue((SKILL_DIR / rel).exists(), rel)
        for part in ("workflows/eval.js", "scripts/vafer_eval.py", "examples/judge-ties", " prep ", " score ",
                     "mark.py", "est_minutes", "TOO FEW", "NOTHING TO FIX", "ADOPT", "KEEP OLD"):
            self.assertIn(part, body)

    def test_skill_names_every_example_and_the_judge_metric(self):
        body = split_skill()[1]
        examples = set(re.findall(r"examples/([\w-]+)", body))
        self.assertEqual(examples, {"judge-ties", "editor-readability"})
        for name in examples:
            self.assertTrue((SKILL_DIR / "examples" / name / "spec.json").is_file(), name)
        for part in ("`judge`", " pairs ", "inconsistent", "est_tokens", "both orders", "token"):
            self.assertIn(part, body)

    def test_launch_passes_prep_args_unchanged(self):
        body = split_skill()[1]
        launch = re.search(r"Workflow\(\{.*?\}\)", body, re.S)
        self.assertIsNotNone(launch)
        self.assertIn("args: <the args object prep printed, plus language set to the user language>", launch.group(0))
        self.assertNotIn("script:", launch.group(0))  # prep's args carry the script path
        self.assertNotIn("...<prep", body)

    def test_skill_names_the_placeholders_and_the_gate(self):
        body = split_skill()[1]
        for part in ("{RUN}", "{PYTHON}", "{SPEC}"):
            self.assertIn(part, body)
        gate = next(line for line in body.splitlines() if line.startswith("- `NOTHING TO FIX`"))
        self.assertIn("80%", gate)
        self.assertIn("control", gate.split("80%", 1)[1])  # the new brief does not beat the control
        self.assertIn("p ≤ 0.05", gate)
        self.assertIn("16 hücre + 16 jüri · 33 ajan · low/medium · ~3 dk · ~2 M token", body)

    def test_skill_says_8_reps_for_a_judge_metric_and_too_few_covers_the_undecided_case(self):
        body = split_skill()[1]
        self.assertIn("8 reps", body)
        self.assertNotIn("under 5 reps never reach", body)
        few = next(line for line in body.splitlines() if line.startswith("- `TOO FEW`"))
        self.assertIn("lost none", few)
        self.assertIn("p ≤ 0.05", few)

    def test_script_budget_and_stdlib_only(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertLessEqual(len(source.splitlines()), MAX_SCRIPT_LINES)
        tree = ast.parse(source)
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertLessEqual(mods, STDLIB)

    def test_workflow_budget(self):
        source = WORKFLOW.read_text(encoding="utf-8")
        self.assertLessEqual(len(source.splitlines()), MAX_WORKFLOW_LINES)
        for banned in ("Date.now", "Math.random"):
            self.assertNotIn(banned, source)


class EndToEndTest(unittest.TestCase):
    """prep on the example, every cell filled by hand through mark.py, then score: the new arm spreads its numbers."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_prep_mark_score_gives_adopt(self):
        run = self.tmp / "run"
        code, out = run_cmd(SCRIPT, "prep", EXAMPLE / "spec.json", run)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["cells"], 15)
        self.assertEqual(len(out["args"]["cells"]), 15)
        arms = {cid: c["arm"] for cid, c in json.loads((run / "cells.json").read_text(encoding="utf-8"))["cells"].items()}
        self.assertEqual(sorted(set(arms.values())), ["control", "new", "old"])
        ideas = len(re.findall(r"^\d+\. ", (EXAMPLE / "fixture" / "ideas.md").read_text(encoding="utf-8"), re.M))
        for cid, arm in sorted(arms.items()):
            cell = run / "cells" / cid
            code, mark = run_cmd(run / "mark.py", cid, "start")
            self.assertEqual(code, 0, mark)
            self.assertTrue((cell / "TASK.md").is_file())
            # wide for new; clustered for old and the control: most ideas get a 3, more than the 0.4 pass share
            numbers = [1, 2, 3, 4, 5] if arm == "new" else [3, 3, 3, 4]
            scores = [{"id": i, "score": numbers[i % len(numbers)]} for i in range(1, ideas + 1)]
            (cell / "scores.json").write_text(json.dumps({"scores": scores, "top": list(range(1, 9))}), encoding="utf-8")
            code, mark = run_cmd(run / "mark.py", cid, "end")
            self.assertEqual(code, 0, mark)
            self.assertIn("end", mark)
        code, out = run_cmd(SCRIPT, "score", run)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["verdict"], "ADOPT", out)
        self.assertEqual((out["valid"], out["cells"]), (15, 15))
        self.assertTrue(out["line"].startswith("vafer:eval ADOPT"), out["line"])
        self.assertIn("control fails", out["line"])
        scores = json.loads((run / "scores.json").read_text(encoding="utf-8"))
        self.assertTrue(all(c["valid"] for c in scores["cells"].values()))
        tests = scores["tests"]
        self.assertLess(tests["ties"]["new"], tests["ties"]["old"])
        self.assertGreater(tests["stdev"]["new"], tests["stdev"]["old"])
        self.assertFalse(tests["scored"]["broken"])
        self.assertTrue((run / "eval.md").is_file())


if __name__ == "__main__":
    unittest.main()
