"""The skill-selection suite in evals/ and the release texts, checked offline. The suite itself is paid and runs by hand."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from test_distribution import list_new_files, package
from test_hooks import posix_shell

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "evals/skill-selection"
COMMAND = "claude plugin eval . --tag selection --runs 1 -j 4 --ablation none --scaffold --no-publish --max-cost-usd 6"
CONTEXT = "context: {scaffold_script: project.sh}\n"
CASE = """schema_version: "1.1"
name: %(name)s
tags: [selection, %(tag)s, %(language)s]
runs: 1
%(context)sexecution:
  prompt: |-
    %(prompt)s
  max_turns: 4
  timeout_seconds: 180
  allowed_tools: [Read, Glob, Grep, Skill]
graders:
%(graders)s"""
OPENS = r"""  - {name: opens, type: tool_used, tool: Skill, input_match: '"skill"\s*:\s*"vafer:%(accepted)s"'}
  - {name: no-other, type: tool_used, tool: Skill, input_match: '"skill"\s*:\s*"(?!vafer:%(accepted)s")', min: 0, max: 0}
"""
NONE = "  - {name: none, type: tool_used, tool: Skill, min: 0, max: 0}\n"
ACCEPTED = dict.fromkeys(("research", "deep-research"), "(deep-)?research")  # the two accept each other
TURKISH = re.compile("[çğıöşüÇĞİÖŞÜ]")


def read(path):
    """The text of a file, whatever line endings the checkout gave it."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def expected(name, language, prompt, project):
    skill = name.rpartition("-")[0]
    graders = NONE if skill == "none" else OPENS % {"accepted": ACCEPTED.get(skill, skill)}
    return CASE % dict(name=name, tag=skill, language=language, prompt=prompt, graders=graders, context=CONTEXT if project else "")


def cases():
    """{name: (language, prompt, whether it names a project script)} as the files say."""
    found = {}
    for path in sorted(SUITE.glob("*/case.yaml")):
        text = read(path)
        tags, prompt = re.search(r"^tags: \[.*, (\w+)\]$", text, re.M), re.search(r"^  prompt: \|-\n    (.+)$", text, re.M)
        found[path.parent.name] = (tags and tags[1], prompt and prompt[1], "scaffold_script" in text)
    return found


class SelectionSuite(unittest.TestCase):
    def setUp(self):
        self.cases = cases()
        self.assertEqual(len(self.cases), 39)

    def test_every_case_follows_the_template(self):
        for name, (language, prompt, project) in self.cases.items():
            with self.subTest(case=name):
                self.assertEqual(read(SUITE / name / "case.yaml"), expected(name, language, prompt, project))
                self.assertEqual(language, "tr" if TURKISH.search(prompt) else "en")

    def test_three_cases_per_skill_and_six_without(self):
        skills = {path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")}
        self.assertEqual(len(skills), 11)
        self.assertEqual(set(self.cases), {f"{skill}-{n}" for skill in skills for n in (1, 2, 3)} | {f"none-{n}" for n in range(1, 7)})
        self.assertEqual({path.name for path in SUITE.iterdir()}, set(self.cases))
        for skill in skills | {"none"}:
            spoken = {case[0] for name, case in self.cases.items() if name.rpartition("-")[0] == skill}
            self.assertEqual(spoken, {"tr", "en"}, skill)

    def test_no_prompt_gives_the_answer_away(self):
        prompts = [prompt for _, prompt, _ in self.cases.values()]
        self.assertEqual(len(set(prompts)), 39)
        for name, (_, prompt, _) in self.cases.items():
            with self.subTest(case=name):
                self.assertNotRegex(prompt, r"(?i)(?<!\.)\bvafer\b")  # .vafer is a folder that a user can see
                self.assertNotRegex(prompt, r"(?:^|\s)[/$][A-Za-z]")
                self.assertNotRegex(prompt, rf"(?i)\b{name.rpartition('-')[0]}\b")

    def test_a_project_script_exists_where_it_is_named(self):
        named = {name for name, case in self.cases.items() if case[2]}
        self.assertEqual({path.parent.name for path in SUITE.glob("*/project.sh")}, named)
        self.assertEqual(len(named), 21)
        for name in named:
            data = (SUITE / name / "project.sh").read_bytes()
            self.assertTrue(data.startswith(b"#!/bin/bash\n"), name)
            self.assertNotIn(b"\r", data, name)
        shown = subprocess.run(["git", "check-attr", "eol", "--", "evals/skill-selection/plan-1/project.sh"], cwd=ROOT,
                               check=True, capture_output=True, text=True).stdout
        self.assertEqual(shown.strip(), "evals/skill-selection/plan-1/project.sh: eol: lf")

    def test_the_scripts_create_what_the_prompts_name(self):
        shell = posix_shell("bash")
        if not shell:
            self.skipTest("no bash")
        users = {}
        for name, (_, prompt, _) in self.cases.items():
            files = re.findall(r"[\w./-]+\.(?:md|py)\b|(?<!\S)\.vafer\b", prompt)
            if (SUITE / name / "project.sh").is_file():
                users.setdefault((SUITE / name / "project.sh").read_bytes(), {})[name] = files
            else:
                self.assertEqual(files, [], f"{name} names files that nothing creates")
        self.assertEqual(len(users), 9)
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        for script, wanted in users.items():
            with self.subTest(cases=sorted(wanted)), tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                folder = Path(tmp) / "project"
                folder.mkdir()
                (Path(tmp) / "project.sh").write_bytes(script)
                run = subprocess.run([shell, "../project.sh"], cwd=folder, env=env, capture_output=True, timeout=120)
                self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
                self.assertTrue(any(folder.iterdir()))
                for name, files in wanted.items():
                    for file in files:
                        self.assertTrue((folder / file).exists(), f"{name}: {file}")

    def test_the_page_gives_the_command_and_its_cost(self):
        page = read(ROOT / "evals/README.md")
        self.assertLessEqual(len(page.split()), 150)
        self.assertIn(f"\n{COMMAND}\n", page)
        for part in ("paid", "optional", "10 cents"):
            self.assertIn(part, page)


class ReleaseTexts(unittest.TestCase):
    def setUp(self):
        path = ROOT / "CHANGELOG.md"
        self.assertTrue(path.is_file(), "no CHANGELOG.md")
        self.log, self.readme = read(path), read(ROOT / "README.md")

    def test_one_version_everywhere(self):
        releases = re.findall(r"^## (\S+)$", self.log, re.M)
        self.assertEqual(releases[-2:], ["0.10.0", "0.9.0"])
        market = json.loads(read(ROOT / ".claude-plugin/marketplace.json"))
        self.assertEqual(json.loads(read(ROOT / ".claude-plugin/plugin.json"))["version"], releases[0])
        self.assertEqual([p["version"] for p in market["plugins"]], [releases[0]])
        for form in (f"**VAFER {releases[0]}**", f"<sub>vafer {releases[0]} ·", f"--tag v{releases[0]}`"):
            self.assertIn(form, self.readme)
        self.assertEqual(package.version(ROOT), releases[0])

    def test_the_changelog_names_what_replaces_the_removed_skills(self):
        self.assertRegex(self.log, r"(?m)^- Use `/vafer:finish <run>` instead of `/vafer:doctor <run>`\.")
        self.assertRegex(self.log, r"(?m)^- .*`vafer:workspace`.*\]\(skills/build/references/workspace\.md\)")
        for link in re.findall(r"\]\(([^)#]+)", self.log):
            self.assertTrue((ROOT / link).is_file(), link)

    def test_the_readme_keeps_the_news_short(self):
        news = self.readme.split("\n## New in 0.10\n")[1].split("\n## ")[0]
        self.assertLessEqual(len(re.findall(r"^- ", news, re.M)), 5)
        self.assertIn("](CHANGELOG.md)", news)
        self.assertNotRegex(self.readme, r"(?m)^#+ (?:What changed|Upgrading)")
        for heading in ("### Upgrading to 0.9", "### Upgrading from 0.7"):
            self.assertIn(f"\n{heading}\n", self.log.split("\n## 0.9.0\n")[1])

    def test_the_codex_package_contains_the_changelog(self):
        list_new_files(self)
        with tempfile.TemporaryDirectory() as tmp:
            package.build(Path(tmp) / "package")
            self.assertEqual(read(Path(tmp) / "package/.source/CHANGELOG.md"), self.log)


if __name__ == "__main__":
    unittest.main()
