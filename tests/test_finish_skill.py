"""Closing a run: where it started, the commands the finish skill shows, eleven skills and the shared workspace page."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_build as build
import test_build_skill as texts
import test_distribution as distribution
import test_hooks as hooks
import test_release as release
import test_skill_hygiene as hygiene

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
MAX_WORDS = 750  # it covers what two skills did
ROOT, git, block, plan = build.REPOSITORY, build.git, build.block, build.plan
FINISH, PAGE = ROOT / "skills/finish/SKILL.md", ROOT / "skills/build/references/workspace.md"
ELEVEN = {"research", "deep-research", "brainstorm", "design", "plan", "build", "debug", "verify", "eval", "review", "finish"}
RUN_BRANCH = "vafer-build/2026-12-04-greet"


def read(path):
    return path.read_text(encoding="utf-8")


def fenced(text):
    """The lines of each fenced block."""
    return [part.strip().splitlines() for part in re.findall(r"^```\w*\n(.*?)^```", text, re.M | re.S)]


def part(text, start, end):
    """The text from one marker up to the next."""
    return text.split(start, 1)[1].split(end, 1)[0]


class StartBranchTest(build.RepoCase):
    def recorded(self):
        return json.loads(read(self.run / "run.json"))

    def inspected(self):
        found = []
        for command in ("finish", "doctor"):
            code, out = self.cli(command, self.run)
            self.assertEqual(code, 0, out)
            found.append((out.get("from", "missing"), out.get("run_branch", "missing"), out["branch"]))
        self.assertEqual(found[0], found[1])
        return found[0]

    def test_a_run_records_the_branch_it_left_and_a_resume_keeps_it(self):
        for name in ("main", "master"):
            with self.subTest(branch=name):
                git(self.repo, "switch", "-q", "main") if name == "main" else git(self.repo, "switch", "-q", "-c", name, "main")
                self.run = self.repo / f".vafer/build/2026-12-04-{name}"
                for _ in range(2):  # the second start is a resume, on the run branch
                    self.assertEqual(self.start()[0], 0)
                    self.assertEqual(self.recorded().get("from"), name)

    def test_a_run_on_an_existing_branch_left_none(self):
        git(self.repo, "switch", "-q", "-c", "feature")
        for _ in range(2):
            self.assertEqual(self.start()[0], 0)
            self.assertIsNone(self.recorded().get("from", "missing"))
        self.assertEqual(self.inspected(), (None, "feature", "feature"))

    def test_a_folder_without_a_build_is_named_in_one_sentence(self):
        self.write(".vafer/research/2026-12-20-x/report.md", "findings")
        for folder in (self.repo / ".vafer/research/2026-12-20-x", self.repo / ".vafer/none"):
            for command in ("finish", "doctor", "status"):
                with self.subTest(command, folder=folder.name):
                    self.assertEqual(self.cli(command, folder), (2, {
                        "ok": False, "error": f"no build was started in {folder}: the folder has no run.json"}))
            for command, more in (("package", ()), ("gate", ("--tasks", "T1")), ("brief", ("review",))):
                self.assertIn("run.json missing; run start first", self.cli(command, folder, *more)[1]["error"])

    def test_finish_and_doctor_name_both_branches_wherever_head_is(self):
        self.start()
        self.assertEqual(self.inspected(), ("main", RUN_BRANCH, RUN_BRANCH))
        git(self.repo, "switch", "-q", "main")
        self.assertEqual(self.inspected(), ("main", RUN_BRANCH, "main"))

    def test_a_record_of_an_older_version_has_no_such_field(self):
        self.start()
        state = self.recorded()
        state.pop("from", None)
        (self.run / "run.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(self.inspected(), (None, RUN_BRANCH, RUN_BRANCH))
        self.assertEqual(self.start()[0], 0)
        self.assertIsNone(self.recorded().get("from", "missing"))


def posix():
    """A POSIX shell. Git for Windows brings one along, also when the first bash on the path is the launcher of WSL."""
    if found := hooks.posix_shell("bash") or hooks.posix_shell("sh"):
        return found
    folder = Path(subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip())
    return next((str(up / "bin/sh.exe") for up in folder.parents if (up / "bin/sh.exe").is_file()), None)


class MergeBlockTest(build.RepoCase):
    """The Merge block of the skill, line by line, on a finished run. A comment names the condition of its line."""
    UPSTREAM, BEHIND, MOVED = "when <from> has an upstream", "when it is behind its upstream", "when <from> has commits that <branch> lacks"

    def setUp(self):
        super().setUp()
        self.sh = posix()
        if not self.sh:
            self.skipTest("no POSIX shell")

    def finished(self, file):
        suite = ("python -c \"import os; assert os.path.exists('other.txt') == (os.popen('git branch --show-current')"
                 ".read().strip() == 'main')\"")  # on main the suite has to see the merged files
        code, out = self.start(plan(block("T1", files=file), header=f"Goal: Add a greeting.\nSuite: {suite}"))
        self.assertEqual(code, 0, out)
        self.write(file, "from the run\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        out = self.cli("finish", self.run)[1]
        self.values = {"<from>": out.get("from") or "", "<branch>": out.get("run_branch") or "", "<the suite command>": suite}

    def commit(self, message, **files):
        """Commit these files on the branch that is checked out. An ignored one too."""
        for name, text in files.items():
            self.write(name, text)
        git(self.repo, "add", "-f", "--", *files)
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def commit_on_main(self, file):
        git(self.repo, "switch", "-q", "main")
        made = self.commit("Meanwhile", **{file: "from main\n"})
        git(self.repo, "switch", "-q", RUN_BRANCH)
        return made

    def remote_moved(self, file):
        """A bare remote that main follows, and a commit there that this repository has not seen."""
        folder = Path(tempfile.mkdtemp(prefix="vafer-remote-"))
        self.addCleanup(hooks.shutil.rmtree, folder, ignore_errors=True)
        git(folder, "init", "-q", "--bare", "-b", "main", "bare.git")
        git(self.repo, "remote", "add", "origin", (folder / "bare.git").as_posix())
        git(self.repo, "push", "-q", "-u", "origin", "main")
        git(folder, "clone", "-q", "bare.git", "other")
        other = folder / "other"
        (other / file).write_text("from others\n", encoding="utf-8")
        git(other, "add", "-f", file)
        git(other, "-c", "user.name=Other", "-c", "user.email=other@example.invalid", "commit", "-q", "-m", "By others")
        git(other, "push", "-q")
        return git(other, "rev-parse", "HEAD")

    def lines(self, *met):
        """The commands of the block without those whose condition is not met."""
        text = read(FINISH)
        self.assertIn("### Merge\n", text)
        [found] = fenced(part(text, "### Merge\n", "\n### "))
        split = [[side.strip() for side in line.partition("  #")[::2]] for line in found]
        self.assertEqual([when for _, when in split if when], [self.UPSTREAM, self.BEHIND, self.MOVED])
        found = [line for line, when in split if not when or when in met]
        for name, value in self.values.items():
            found = [line.replace(name, value) for line in found]
        self.assertNotRegex("\n".join(found), r"[<>]")
        return found

    def shell(self, line):
        return subprocess.run([self.sh, "-c", line], cwd=self.repo, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def until_failure(self, *met):
        """Run the lines up to the first that fails. Returns it with its error output, or None."""
        for line in self.lines(*met):
            done = self.shell(line)
            if done.returncode:
                return line, done.stdout + done.stderr
        return None

    def merged(self, before, tip):
        self.assertEqual(git(self.repo, "branch", "--show-current"), "main")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD^1", "HEAD^2").split(), [before, tip])
        self.assertEqual(git(self.repo, "show", "HEAD:src/t1.py"), "from the run")
        self.assertEqual(git(self.repo, "rev-parse", RUN_BRANCH), tip)
        self.assertEqual(git(self.repo, "status", "--porcelain", "-uall"), "")

    def test_without_a_remote_the_block_merges_into_the_branch_the_run_left(self):
        self.finished("src/t1.py")
        before, tip = self.commit_on_main("other.txt"), git(self.repo, "rev-parse", RUN_BRANCH)
        self.assertEqual(len(self.lines(self.MOVED)), 5)
        self.assertIsNone(self.until_failure(self.MOVED))
        self.merged(before, tip)

    def test_with_a_remote_the_work_of_others_comes_first(self):
        self.finished("src/t1.py")
        theirs, tip = self.remote_moved("other.txt"), git(self.repo, "rev-parse", RUN_BRANCH)
        self.assertIsNone(self.until_failure(self.UPSTREAM, self.BEHIND, self.MOVED))
        self.merged(theirs, tip)
        self.assertEqual(git(self.repo, "log", "--first-parent", "-2", "--format=%s", "main").split("\n")[1], "By others")

    def test_a_conflict_stops_the_block_and_abort_restores_main(self):
        self.finished("README.md")
        before = self.commit_on_main("README.md")
        self.assertEqual(self.until_failure(self.MOVED)[0], f"git merge --no-ff --no-commit '{RUN_BRANCH}'")
        self.assertIn("`git merge --abort`", read(FINISH))
        git(self.repo, "merge", "--abort")
        self.assertEqual(git(self.repo, "rev-parse", "main", "HEAD").split(), [before, before])
        self.assertEqual(git(self.repo, "status", "--porcelain", "-uall"), "")
        self.assertEqual(read(self.repo / "README.md"), "from main\n")

    def stopped(self, line, *met):
        """The block stops at this line and names .env, which keeps the text of the user."""
        self.write(".env", "KEY=mine\n")
        self.assertEqual(git(self.repo, "status", "--porcelain", "-uall"), "")
        failed = self.until_failure(*met)
        self.assertEqual(read(self.repo / ".env"), "KEY=mine\n")
        self.assertIsNotNone(failed)
        self.assertEqual(failed[0], line)
        self.assertIn(".env", failed[1])

    def test_a_file_that_the_run_stopped_tracking_stays(self):
        self.commit("Settings", **{".env": "KEY=old\n"})
        self.finished("src/t1.py")
        git(self.repo, "rm", "-q", "--cached", ".env")
        self.commit("Untrack", **{".gitignore": ".env\n"})
        self.stopped("git switch --no-overwrite-ignore 'main'")

    def test_an_ignored_file_that_others_began_to_track_stays(self):
        self.commit("Rules", **{".gitignore": ".env\n"})
        self.finished("src/t1.py")
        self.remote_moved(".env")
        self.stopped("git merge --ff-only --no-overwrite-ignore '@{u}'", self.UPSTREAM, self.BEHIND)

    def test_an_ignored_file_that_the_branch_tracks_stays(self):
        self.commit("Rules", **{".gitignore": ".env\n"})
        self.finished("src/t1.py")
        self.commit("Track", **{".env": "KEY=run\n"})
        git(self.repo, "switch", "-q", "main")  # the user is back there already, with a file of that name
        self.stopped(f"git switch --no-overwrite-ignore '{RUN_BRANCH}'")


class FinishTextTest(unittest.TestCase):
    def test_every_command_is_one_the_script_takes(self):
        blocks = "\n".join("```\n" + "\n".join(lines) + "\n```" for lines in fenced(read(FINISH)))
        parsed = [build.vb.arguments().parse_args(args).cmd for args in texts.commands(blocks, short=False)]
        self.assertEqual(parsed, ["finish", "status"])

    def test_no_block_destroys_anything(self):
        blocks = fenced(read(FINISH))
        self.assertEqual(len(blocks), 3)
        for line in sum(blocks, []):
            self.assertNotRegex(line, r"--force|\s-[Df]\b|\b(?:stash|clean|reset)\b")

    def test_the_choice_comes_only_after_pass(self):
        text = read(FINISH)
        self.assertIn("**PASS.**", text)
        passed, other = part(text, "**PASS.**", "**FAIL or INCOMPLETE.**"), part(text, "**FAIL or INCOMPLETE.**", "**No run.**")
        self.assertEqual(re.findall(r"^\d\. (\w+)", passed, re.M), ["Merge", "Open", "Keep"])
        self.assertIn("one question", passed)
        self.assertIn("keep the branch", other)
        self.assertIn("draft pull request", other)
        self.assertNotRegex(other, r"(?m)^\d\. |\bmerge\b")

    def test_the_pull_request_carries_the_card(self):
        section = part(read(FINISH) + "\n### ", "### Pull request\n", "\n### ")
        self.assertEqual(fenced(section), [["git push -u origin '<branch>'",
            'gh pr create --base \'<from>\' --title "<the goal in one line>" --body-file "<run>/card.md"']])
        self.assertIn("leave out `--base", section)  # a run without a starting branch

    def test_the_skill_stays_short(self):
        self.assertLessEqual(len(read(FINISH).split("---\n", 2)[2].split()), MAX_WORDS)

    def test_a_branch_name_never_reaches_the_shell_bare(self):
        commands = [line.split("  #")[0] for line in texts.code(read(FINISH)) if re.match(r"(?:git|gh) ", line)]
        around = re.findall(r"(.?)<(?:from|branch)>(.?)", "\n".join(commands))
        self.assertGreater(len(around), 5)
        self.assertEqual(set(around), {("'", "'")})

    def test_the_pull_request_text_is_safe_and_public(self):
        section = part(read(FINISH), "### Pull request\n", "\n### ")
        self.assertIn("A shell acts on quotes, backticks and dollar signs, so write the title without them.", section)
        self.assertIn("look through it first for user names in paths, addresses and keys", section)

    def test_a_branch_without_a_run_is_covered(self):
        text = part(read(FINISH), "**No run.**", "### Merge")
        for phrase in ("no verdict and no card", "Name uncommitted files", "Run the full suite", "After a PASS ask the question above",
                       "`git merge-base`", "Write the pull request text from the commits"):
            self.assertIn(phrase, text)
        shell = posix()
        if not shell:
            self.skipTest("no POSIX shell")
        [command] = [span for span in texts.code(text) if "vafer_verify.py" in span]
        command = command.replace("<this skill's folder>", FINISH.parent.as_posix()).replace("<the suite>", "python -m unittest discover -s tests")
        with tempfile.TemporaryDirectory() as tmp:
            made = subprocess.run([shell, (ROOT / "evals/skill-selection/finish-1/project.sh").as_posix()], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            before = git(tmp, "status", "--porcelain", "-uall")
            self.assertEqual(before, "?? tests/test_slug.py")
            done = subprocess.run([shell, "-c", command], cwd=tmp, capture_output=True, text=True, encoding="utf-8",
                                  env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            self.assertEqual((done.returncode, json.loads(done.stdout)["result"]), (0, "PASS"), done.stdout)
            self.assertEqual(git(tmp, "status", "--porcelain", "-uall"), before)

    def test_the_codex_build_skill_describes_the_closeout(self):
        entry = read(ROOT / ".agents/skills/build/SKILL.md")
        self.assertNotIn("read-only closeout", entry)
        self.assertIn("[$vafer:finish](../finish/SKILL.md), which shows what is left and offers a merge, a pull request or keeping the branch", entry)

    def test_the_codex_entry_waits_for_the_choice(self):
        entry = read(ROOT / ".agents/skills/finish/SKILL.md")
        self.assertIn("[Close or explain a run](../../../skills/finish/SKILL.md)", entry)
        self.assertIn("Nothing is merged, pushed or deleted before the user has chosen.", entry)
        described = [re.search(r"^description: (.+)$", text, re.M)[1] for text in (entry, read(FINISH))]
        self.assertEqual(described[0], described[1])


class ElevenSkillsTest(unittest.TestCase):
    def test_every_list_holds_the_same_eleven(self):
        for folder in ("skills", ".agents/skills"):
            self.assertEqual({p.parent.name for p in (ROOT / folder).glob("*/SKILL.md")}, ELEVEN, folder)
            self.assertEqual({p.name for p in (ROOT / folder).iterdir() if any(p.rglob("*.md"))}, ELEVEN, folder)
        for module in (hooks, hygiene, release):
            self.assertEqual(sorted(module.SKILL_NAMES), sorted(ELEVEN), module.__name__)
        for path in ("AGENTS.md", "hooks/routing.md"):
            self.assertEqual(sorted(re.findall(r"^\|.*\| vafer:([\w-]+) \|", read(ROOT / path), re.M)), sorted(ELEVEN), path)
        self.assertEqual(sorted(re.findall(r"^\| \[`vafer:([\w-]+)`\]", read(ROOT / "README.md"), re.M)), sorted(ELEVEN))
        self.assertIn("the eleven VAFER skills", read(ROOT / ".claude-plugin/marketplace.json"))

    def test_the_removed_skills_are_named_nowhere(self):
        files = [ROOT / "AGENTS.md", ROOT / "README.md"]
        for folder in ("skills", ".agents", "hooks", ".claude-plugin"):
            files += [p for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        gone = re.compile(r"vafer:(?:doctor|workspace)|skills/(?:doctor|workspace)|thirteen", re.I)
        self.assertGreater(len(files), 40)
        self.assertEqual({p.relative_to(ROOT).as_posix(): found for p in files if (found := gone.findall(read(p)))}, {})
        self.assertNotRegex(read(ROOT / "README.md"), r"(?i)\b(?:nine|ten|twelve) skills")


class WorkspacePageTest(unittest.TestCase):
    def named(self, folder, name):
        """The page as a skill names it, resolved from the skill's folder."""
        found = re.findall(r"[`(]([\w./-]*workspace\.md)[`)]", read(folder / name / "SKILL.md"))
        return [(folder / name / path).resolve() for path in found]

    def test_the_page_keeps_its_rules(self):
        self.assertTrue(PAGE.is_file())
        for word in ("sibling", "worktree", "one writer", "vafer:finish"):
            self.assertIn(word, read(PAGE))

    def test_every_skill_names_the_page(self):
        for name in sorted(ELEVEN):
            with self.subTest(skill=name):
                self.assertEqual(self.named(ROOT / "skills", name), [PAGE.resolve()])
        self.assertEqual(self.named(ROOT / ".agents/skills", "build"), [PAGE.resolve()])
        self.assertIn("](skills/build/references/workspace.md)", read(ROOT / "AGENTS.md"))

    def test_the_codex_package_holds_the_page(self):
        distribution.list_new_files(self)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp).resolve() / "vafer"
            distribution.package.build(bundle)
            page = bundle / ".source/skills/build/references/workspace.md"
            self.assertTrue(page.is_file())
            self.assertEqual({p.parent.name for p in bundle.glob("*/SKILL.md")}, ELEVEN)
            links = re.findall(r"\]\(([^)]*workspace\.md)\)", read(bundle / "SKILL.md"))
            self.assertEqual([os.path.normpath(bundle / link) for link in links], [str(page)])
            for name in sorted(ELEVEN):
                self.assertEqual(self.named(bundle / ".source/skills", name), [page], name)
            self.assertEqual(self.named(bundle, "build"), [page])


if __name__ == "__main__":
    unittest.main()
