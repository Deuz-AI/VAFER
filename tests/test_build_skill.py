"""The two ways a plan is built, in the script and in the texts that explain them, and the hygiene of the build skill."""
from __future__ import annotations

import re
import shlex
import unittest

import test_build as build
from vafer_brief import ROLES

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
vb, block, plan = build.vb, build.block, build.plan
ROOT, SKILL_DIR, WORKFLOW = build.REPOSITORY, build.SKILL_DIR, build.WORKFLOW
SKILL, CODEX, README = SKILL_DIR / "SKILL.md", ROOT / ".agents/skills/build/SKILL.md", ROOT / "README.md"
MAX_SKILL_WORDS = 665
MAX_DESCRIPTION_CHARS = 450
MAX_COMPATIBILITY_CHARS = 500
MAX_WORKFLOW_LINES = 250
ALLOWED_FRONTMATTER = {"name", "description", "license", "compatibility", "metadata"}
COMMANDS = {"lint", "start", "brief", "gate", "package", "status", "doctor", "finish"}
RULE = "Launch at once after `/vafer:build` or a request this size; otherwise wait for a yes"


def read(path):
    return path.read_text(encoding="utf-8")


def split_skill():
    _, frontmatter, body = read(SKILL).split("---\n", 2)
    return frontmatter, body


def sections(body):
    """The text below each heading of the second level, by heading."""
    return dict(part.split("\n", 1) for part in body.split("\n## ")[1:])


def risky(text):
    return text.replace("\nDo:", "\nRisk: high\nDo:")


def script_table(readme):
    """The README's table of the build script."""
    return readme.split("\n`skills/build/scripts/vafer_build.py`\n")[1].split("\n`skills/")[0]


def code(text):
    """Every line of a fenced block and every inline code span outside of one."""
    parts = re.split(r"^```.*$", text, flags=re.M)
    lines = [line.strip() for part in parts[1::2] for line in part.splitlines()]
    return lines + re.findall(r"`([^`\n]+)`", "\n".join(parts[::2]))


def commands(text, short=True):
    """The arguments of each vafer_build.py command in a text. short also takes those shown without the script's path."""
    found = []
    for span in code(text):
        if full := re.search(r"vafer_build\.py\"?\s+([^\s·].*)", span):
            found.append(shlex.split(full[1]))
        elif short and re.match(rf"(?:{'|'.join(COMMANDS)}) ", span):
            found.append(shlex.split(span))
    return found


class ModeTest(build.RepoCase):
    def tasks(self, count, risk=False):
        blocks = [block(f"T{i}") for i in range(1, count + 1)]
        return plan(risky(blocks[0]) if risk else blocks[0], *blocks[1:])

    def test_the_size_of_the_plan_decides_the_mode_and_the_agents(self):
        for count, risk, expected in ((1, False, ("session", 1, 13)), (3, False, ("session", 1, 19)), (3, True, ("session", 2, 19)),
                                      (4, False, ("workflow", 6, 22)), (4, True, ("workflow", 7, 22)), (12, False, ("workflow", 14, 46))):
            with self.subTest(tasks=count, risk=risk):
                out = vb.lint_text(self.tasks(count, risk))
                self.assertEqual((out.get("mode"), out["est_agents"], out["est_minutes"]), expected)

    def test_lint_and_start_print_the_same_mode_and_cost(self):
        for count, risk, expected in ((3, False, ("session", 1)), (4, False, ("workflow", 6)), (3, True, ("session", 2))):
            with self.subTest(tasks=count, risk=risk):
                self.run = self.repo / f".vafer/build/2026-12-27-{count}-{risk}"
                started = self.start(self.tasks(count, risk))
                for exit_code, out in (started, self.cli("lint", self.run / "plan.md")):
                    self.assertEqual((exit_code, out.get("mode"), out["est_agents"]), (0, *expected), out)

    def test_a_resume_keeps_the_mode_of_the_plan_and_counts_what_is_left(self):
        text = self.tasks(7)
        self.assertEqual(self.start(text)[1]["est_agents"], 9)
        for i in range(1, 7):
            self.write(f"src/t{i}.py", "x = 1\n")
            self.assertEqual(self.cli("gate", self.run, "--tasks", f"T{i}")[0], 0)
        out = self.start(text)[1]
        self.assertEqual([t["id"] for t in out["tasks"]], ["T7"])
        self.assertEqual((out.get("mode"), out["est_agents"], out["est_minutes"]), ("workflow", 3, 13))

    def test_a_resumed_small_plan_counts_the_reviews_that_are_left(self):
        text = plan(risky(block("T1")), block("T2"), risky(block("T3")))
        self.assertEqual(self.start(text)[1]["est_agents"], 3)
        self.write("src/t1.py", "x = 1\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        out = self.start(text)[1]
        self.assertEqual((out.get("mode"), out["pending_reviews"], out["est_agents"]), ("session", ["T1"], 3))


class CommandTest(unittest.TestCase):
    """Every command a text shows is one the script takes."""

    def check(self, args):
        parsed = vb.arguments().parse_args(args)
        if parsed.cmd == "brief":
            self.assertIn(parsed.role, ROLES)
            self.assertEqual(bool(parsed.task), parsed.role in ("implement", "check"))
        if parsed.cmd == "gate":
            self.assertEqual(bool(parsed.tasks) + bool(parsed.blocked) + parsed.fix, 1)
            self.assertTrue(parsed.blocked or parsed.fix and parsed.blocked is not None or not parsed.reason)
            self.assertTrue(parsed.fix or parsed.exempt is None)
        return (parsed.cmd, parsed.role) if parsed.cmd == "brief" else parsed.cmd

    def shown(self, text, short=True):
        found = set()
        for args in commands(text, short):
            with self.subTest(args=args):
                found.add(self.check(args))
        return found

    def test_the_parser_refuses_what_the_script_does_not_know(self):
        self.assertTrue(hasattr(vb, "arguments"))
        self.assertEqual(self.check(["gate", "<run>", "--fix", "--exempt", "words"]), "gate")
        for args in (["lint", "plan.md", "--width", "1"], ["build", "<run>"], ["start", "<run>"]):
            with self.assertRaises(vb.Refuse):
                vb.arguments().parse_args(args)

    def test_the_build_skills_show_real_commands(self):
        roles = {("brief", role) for role in ("implement", "check", "review", "fix")}
        self.assertLessEqual({"lint", "start", "status"} | roles, self.shown(split_skill()[1]))
        self.assertLessEqual({"lint", "start", "status"}, self.shown(read(CODEX)))

    def test_the_readme_shows_every_command(self):
        table = script_table(read(README))
        shown = self.shown(table)
        self.assertEqual({item if isinstance(item, str) else item[0] for item in shown}, COMMANDS)
        self.assertEqual({item[1] for item in shown if not isinstance(item, str)}, set(ROLES))
        gate = [args for args in commands(table) if args[0] == "gate"]
        self.assertEqual({option for args in gate for option in args if option.startswith("--")},
                         {"--tasks", "--message", "--blocked", "--reason", "--fix", "--exempt"})
        self.shown(read(README), short=False)

    def test_the_other_skills_show_real_commands(self):
        for name, wanted in (("plan", {"lint"}), ("verify", {"status", ("brief", "review")}),
                             ("review", {("brief", "check"), ("brief", "review")}), ("finish", {"finish", "status"})):
            self.assertLessEqual(wanted, self.shown(read(ROOT / f"skills/{name}/SKILL.md"), short=False), name)
        for path in sorted((ROOT / ".agents/skills").glob("*/SKILL.md")):
            self.shown(read(path), short=False)


class TwoWaysTest(unittest.TestCase):
    """The build skill, the Codex skill, the README and the routing table tell the same story."""

    def test_the_parts_stand_in_the_order_of_the_work(self):
        self.assertEqual(list(sections(split_skill()[1])), ["Before building", "In this session", "As a workflow", "Deliver", "Resume"])

    def test_before_building_the_user_sees_the_cost_and_agrees(self):
        body = split_skill()[1]
        before = sections(body)["Before building"]
        for part in ("`est_agents`", "`est_minutes`", "`mode`", "`session`", "`workflow`", "up to three tasks", RULE):
            self.assertIn(part, before)
        self.assertLess(body.index(RULE), body.index("Workflow({"))
        self.assertLess(body.index("## Before building"), body.index("## In this session"))

    def test_without_the_workflow_tool_the_session_builds(self):
        body = split_skill()[1]
        self.assertRegex(body, r"Without the `Workflow` tool, build [^.]*in this session")
        self.assertNotRegex(body, r"in one line and stop")

    def test_the_session_follows_the_briefs_in_order(self):
        session = sections(split_skill()[1]).get("In this session", "")
        steps = ['`start "<run>" "<run>/plan.md" "<repo>"`', '`brief "<run>" implement --task T1`', '`brief "<run>" check --task T1`',
                 '`brief "<run>" review`', "`to_fix`", '`brief "<run>" fix`', '`status "<run>"`']
        for step in steps:
            self.assertIn(step, session)
        places = [session.index(step) for step in steps]
        self.assertEqual(places, sorted(places))
        for part in ("fresh subagent", "second attempt", '`effort: "high"`', "Without a subagent tool", "reviewed its own work"):
            self.assertIn(part, session)

    def test_the_workflow_way_and_the_resume(self):
        parts = sections(split_skill()[1])
        workflow = parts.get("As a workflow", "")
        for part in ("workflows/build.js", "brief", "second attempt", "review and fix"):
            self.assertIn(part, workflow)
        self.assertIn("card.md", parts["Deliver"])
        self.assertIn("`resumeFromRunId`", parts["Resume"])
        self.assertIn("Tell the user about them", parts["Resume"])

    def test_the_texts_say_where_a_trailer_goes(self):
        parts = sections(split_skill()[1])
        start = next(line for line in parts["In this session"].splitlines() if line.startswith("1. `start "))
        for part in ("at the end of", "Co-Authored-By", '`--trailer "<line>"`'):
            self.assertIn(part, start)
        self.assertRegex(parts["As a workflow"].split("```")[1], r'\n    trailer: \["<line>"\] // the --trailer lines of session step 1, if any\n')
        both_ways = split_skill()[1].split("\n## ")[0]
        self.assertIn("Never amend these commits: the evidence names them.", both_ways)
        row = next(line for line in script_table(read(README)).splitlines() if line.startswith("| `start "))
        self.assertIn('`--trailer "Co-Authored-By: Name <mail>"`', row)
        news = read(ROOT / "CHANGELOG.md").split("\n### Build\n")[1].split("\n### ")[0]
        self.assertEqual(len([line for line in news.splitlines() if "Co-Authored-By" in line and "--trailer" in line]), 1)

    def test_the_words_for_the_trailer_cost_no_other_rule(self):
        parts = sections(split_skill()[1])
        for name, sentence in (("Before building", "which the script keeps out of git."), ("Before building", "`py -3` when `python` is missing."),
                               ("Resume", "Without the id, or in a session, begin again with the same run folder.")):
            self.assertIn(sentence, parts[name])

    def test_codex_takes_the_session_way_for_every_size(self):
        text = read(CODEX)
        self.assertIn("[In this session](../../../skills/build/SKILL.md#in-this-session)", text)
        self.assertIn("\n## In this session\n", read(SKILL))
        self.assertRegex(text, r"plan of any size")
        self.assertIn("one reviewer, plus one for each high-risk task", text)

    def test_the_readme_and_the_routing_note_name_the_same_cost(self):
        self.assertIn("| vafer:build | 0-1 agent up to 3 tasks, else 1/task + 2; high-risk +1 |", read(ROOT / "hooks/routing.md"))
        rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in read(README).splitlines() if line.startswith("|")]
        at = next(i for i, row in enumerate(rows) if row[0] == "vafer:build" and len(row) == 5)
        self.assertEqual([row[1] for row in rows[at:at + 2]], ["up to 3 tasks", "4 to 12 tasks"])
        self.assertEqual([row[3] for row in rows[at:at + 2]], ["1, plus 1 per high-risk task", "tasks + 2, plus 1 per high-risk task"])
        self.assertEqual(rows[at + 1][0], "")

    def test_the_readme_explains_what_the_script_does(self):
        table = script_table(read(README))
        for part in ("`mode`", "`ignored-file`", "`logs/T1-parked.patch`", "`git apply`", "`unrecorded`", "unfinished edits of the next task"):
            self.assertIn(part, table)
        self.assertIn("its edits move to `logs/T1-parked.patch`", read(README).split("### Verification")[0])

    def test_no_text_speaks_of_waves_or_two_agents_per_task(self):
        gone = re.compile(r"\bwaves?\b|--width|parallel (?:tasks|implementers)|build at once", re.I)
        double = re.compile(r"\b(?:2|two)(?: agents?)?(?: per |/)task|one gate per task", re.I)
        folders = [ROOT / "hooks", *(ROOT / top / name for top in ("skills", ".agents/skills")
                                     for name in ("build", "plan", "design", "debug", "verify", "review", "finish"))]
        files = [path for folder in folders if folder.is_dir() for path in folder.rglob("*") if path.suffix in (".md", ".js", ".py", ".yaml")]
        self.assertIn(SKILL, files)
        for path in files:
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertEqual(gone.findall(read(path)) + double.findall(read(path)), [])
        about = [line for line in read(README).splitlines() if re.search(r"vafer:(?:build|plan)|\*\*(?:Build|Plan)\*\*|\btasks?\b", line)]
        self.assertGreater(len(about), 10)
        self.assertEqual([line for line in about if gone.search(line) or double.search(line)], [])


class SkillHygieneTest(unittest.TestCase):
    def test_frontmatter(self):
        fields = {m[1]: m[2].strip() for m in re.finditer(r"^([A-Za-z][\w-]*):(.*)$", split_skill()[0], re.M)}
        self.assertLessEqual(set(fields), ALLOWED_FRONTMATTER)
        self.assertEqual(fields["name"], "build")
        self.assertLessEqual(len(fields["description"]), MAX_DESCRIPTION_CHARS)
        compatibility = fields["compatibility"]
        self.assertLessEqual(len(compatibility), MAX_COMPATIBILITY_CHARS)
        self.assertNotIn("Claude Code with the Workflow tool", compatibility)
        for part in ("git", "a shell with Python 3", "Workflow tool", "four or more tasks"):
            self.assertIn(part, compatibility)

    def test_skill_is_short_plain_and_names_real_files(self):
        body = split_skill()[1]
        self.assertLessEqual(len(body.split()), MAX_SKILL_WORDS)
        for path in (SKILL, WORKFLOW):
            self.assertEqual(build.EMPHATIC.findall(read(path)), [], path.name)
        for rel in re.findall(r"\b((?:references|scripts|workflows)/[\w.-]+)", body):
            self.assertTrue((SKILL_DIR / rel).is_file(), rel)
        for part in ("workflows/build.js", "references/plan-format.md", "scripts/vafer_build.py"):
            self.assertIn(part, body)

    def test_workflow_budget(self):
        source = read(WORKFLOW)
        self.assertTrue(source.startswith("export const meta = {"))
        self.assertLessEqual(len(source.splitlines()), MAX_WORKFLOW_LINES)
        for banned in ("Date.now", "Math.random", "new Date()"):
            self.assertNotIn(banned, source)


if __name__ == "__main__":
    unittest.main()
