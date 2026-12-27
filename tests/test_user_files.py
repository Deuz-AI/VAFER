"""The commands of the build script keep every folder, file and edit of the user, or say where it is now."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest import mock

import test_brief as briefs
import test_build as build
import test_clean_runs as clean
import vafer_delivery as delivery
import vafer_proof as proof
import vafer_verify as verify

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
NEW = clean.NEW
WITHOUT = "net(50) == 50"  # true in the run without the change
DISCOUNT = "def discount(price, percent):\n    return price * (100 - percent) / 100\n"
DISCOUNT_TEST = """import os
import unittest
from discount import discount


class Discount(unittest.TestCase):
    def test_discount(self):
        {}
"""


def leaves(*steps, when="True"):
    """The test of the price, with these steps in front of its assertion. A step is a (name, bytes) or a statement."""
    lines = "".join(f"            {step if isinstance(step, str) else 'leave(%r, %r)' % step}\n" for step in steps)
    return clean.TEST.partition("        leave(")[0] + f"        if {when}:\n{lines}        self.assertEqual(net(50), 40)\n"


class UserCase(clean.LeftCase):
    def begin_price(self, test=None, text=clean.PLAN, **more):
        super().begin_price(leaves("pass") if test is None else test, text, **more)

    def bytes_of(self, *names):
        return {name: (self.repo / name).read_bytes() for name in names if (self.repo / name).is_file()}

    def events(self, result):
        return [e["reason"] for e in self.cli("doctor", self.run)[1]["events"] if e["result"] == result]

    def blob(self, text):
        """The content that a text such as "price.py as git blob 12ab" points at."""
        return build.git(self.repo, "cat-file", "blob", re.search(r" as git blob ([0-9a-f]{40})\b", text)[1])

    def folders(self, *names):
        return [name for name in names if (self.repo / name).is_dir()]

    def again(self):
        self.tearDown()
        self.setUp()


class Folders(UserCase):
    def discount(self, *lines, files="discount.py, tests/test_discount.py", first=""):
        self.small(build.block("T1", files=files, run="python -m unittest discover -s tests -p test_discount.py", proof=None))
        self.write("discount.py", DISCOUNT)
        self.write("tests/test_discount.py", first + DISCOUNT_TEST.format("\n        ".join(lines)))

    def test_an_old_empty_folder_stays_and_proves_nothing(self):
        (self.repo / "out").mkdir()
        self.discount("discount(1, 1)", "with open('out/report.txt', 'w') as file: file.write('x')", "self.assertTrue(True)")
        code, out = self.gate()
        self.assertEqual((code, out["results"][0]["proof"]["result"]), (1, "vacuous"), out)
        self.assertEqual((out["left"], self.lying("T1")), (["out/report.txt"], {"out/report.txt": b"x"}))
        self.assertEqual((self.folders("out"), list((self.repo / "out").iterdir())), (["out"], []))

    def test_only_the_folders_of_the_command_go(self):
        self.begin_price(leaves("os.path.exists('cache/a.tmp') and os.remove('cache/a.tmp')",
                                *((f"{name}/deep/x.txt", b"x") for name in ("old", "old/inner", "cache", "own", "src"))))
        for name in ("old/inner", "cache", "src"):
            (self.repo / name).mkdir(parents=True)
        self.write("cache/a.tmp", "ignored\n")
        self.passes(*self.gate(), ["cache/deep/x.txt", "old/deep/x.txt", "old/inner/deep/x.txt", "own/deep/x.txt", "src/deep/x.txt"])
        self.assertEqual(self.folders("old", "old/inner", "cache", "src", "own", "old/deep", "old/inner/deep", "cache/deep", "src/deep"),
                         ["old", "old/inner", "cache", "src"])
        self.cli("package", self.run)
        self.assertEqual(self.folders("old", "old/inner", "cache", "src", "own", "old/deep"), ["old", "old/inner", "cache", "src"])
        self.assertEqual(len(self.lying("suite")), 5)

    def test_a_hook_takes_no_folder_with_it(self):
        self.begin_price()
        (self.repo / "old").mkdir()
        self.hook("mkdir -p old/deep && echo x > old/deep/x.txt\n")
        self.passes(*self.gate(), ["old/deep/x.txt"])
        self.assertEqual(self.folders("old", "old/deep"), ["old"])

    def test_a_folder_with_new_files_of_the_task_alone_goes_and_comes_back(self):
        for more, seen in ((None, []), ("pkg/mine", ["pkg"])):
            with self.subTest(more):
                self.again()
                self.discount("self.assertEqual(discount(200, 10), 180)", files="pkg/in/new.txt, tests/test_discount.py, discount.py",
                              first="import os\nprint([x for x in ('pkg', 'pkg/in') if os.path.isdir(x)])\n")
                self.write("pkg/in/new.txt", "new\n")
                if more:
                    (self.repo / more).mkdir()
                code, out = self.gate()
                self.assertEqual((code, out.get("passed")), (0, ["T1"]), out)
                self.assertIn(f"\n{seen}\n", (self.run / "logs/T1-removed.log").read_text(encoding="utf-8"))
                self.assertEqual(self.bytes_of("pkg/in/new.txt").keys(), {"pkg/in/new.txt"})
                self.assertEqual(self.folders("pkg/mine"), [more] if more else [])

    def test_the_old_folder_of_a_deleted_file_stays_empty(self):
        self.write("lib/gone.py", "x = 1\n")
        text = clean.PLAN.replace("Files: price.py,", "Files: lib/gone.py, price.py,")
        self.begin_price(text=text)
        (self.repo / "lib/gone.py").unlink()
        marker, write = {}, proof.write_whole

        def killed(*args):
            self.assertTrue((self.repo / "lib/gone.py").is_file())  # the run without the change has it
            raise SystemExit(9)
        with mock.patch.object(proof, "write_whole", lambda path, value: (marker.update(value), write(path, value))), \
                mock.patch.object(proof, "run_cmd", killed), self.assertRaises(SystemExit):
            self.gate()
        self.assertEqual((self.folders("lib"), list((self.repo / "lib").iterdir())), (["lib"], []))
        self.write("lib/gone.py", "x = 1\n")  # as a killed gate leaves it
        write(self.run / "removed.json", marker)
        self.assertEqual(proof.restore(str(self.repo), self.run), ["lib/gone.py"])
        self.assertEqual((self.folders("lib"), list((self.repo / "lib").iterdir())), (["lib"], []))
        self.passes(*self.gate(), [])
        self.assertEqual(self.folders("lib"), ["lib"])

    def test_what_the_survey_finds(self):
        self.write(".gitignore", "node_modules/\n*.tmp\n")
        self.write("src/a/b.py", "x\n")
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        (self.repo / "src/a/b.py").unlink()
        for name in ("empty/one/two", "src/empty", "node_modules/x", "new/node_modules/y"):
            (self.repo / name).mkdir(parents=True)
        self.write("new/in/.gitignore", "*\n")
        self.write("only/deep/a.tmp", "x\n")
        self.write(".vafer/brainstorm/x/.gitignore", "*\n")
        shutil.rmtree(self.repo / "src/a")
        outside = self.tmp / "outside"
        (outside / "sub").mkdir(parents=True)
        build.link_dir(self.repo / "new/link", outside)
        folders, rules = delivery.survey(str(self.repo))
        build.unlink_dir(self.repo / "new/link")
        root = self.repo.resolve()
        names = {folder.relative_to(root).as_posix() for folder in folders}
        self.assertLessEqual({".", "src", "src/empty", "empty", "empty/one", "empty/one/two", "new", "new/in", "new/node_modules",
                              "only", "only/deep"}, names)
        self.assertEqual([name for name in names if name.startswith((".vafer", ".git/", "new/link/")) or name == "src/a"], [])
        self.assertEqual({path.relative_to(root).as_posix() for path in rules}, {".gitignore", "new/in/.gitignore"})


class Moves(UserCase):
    IGNORED = {".env": "KEY=1\n", "venv/lib.py": "x = 1\n"}
    RULES = {".gitignore": "*.tmp\n.env\nvenv/\n"}
    DECLARED = clean.PLAN.replace("Files: price.py,", "Files: .gitignore, price.py,")

    def assert_in_place(self, *names):
        self.assertEqual(sorted(self.bytes_of(*names)), sorted(names))
        self.assertFalse((self.run / "logs/T1-left").exists())
        self.assertFalse((self.run / "logs/suite-left").exists())

    def test_a_changed_tracked_file_means_that_nothing_moves(self):
        for when in ("True", WITHOUT):
            with self.subTest(when):
                self.again()
                self.begin_price(leaves(("README.md", b"x"), ("notes.md", b"mine"), when=when))
                code, out = self.gate()
                self.refuses("README.md, notes.md", code, out)
                self.assertNotIn("moved", out["error"])
                self.assert_in_place("README.md", "notes.md")

    def test_a_rewritten_gitignore_moves_no_ignored_file(self):
        for text, when in ((clean.PLAN, "True"), (self.DECLARED, "True"), (clean.PLAN, WITHOUT)):
            with self.subTest(declared=text != clean.PLAN, when=when):
                self.again()
                self.begin_price(leaves((".gitignore", b"# none\n"), ("notes.md", b"mine"), when=when), text, **self.RULES)
                for name, data in self.IGNORED.items():
                    self.write(name, data)
                code, out = self.gate()
                self.refuses(".gitignore, .env, notes.md, venv/lib.py", code, out)
                self.assert_in_place(*self.IGNORED, "notes.md", ".gitignore")

    def test_a_changed_rule_that_uncovers_nothing_is_named_too(self):
        self.begin_price(leaves((".gitignore", b"*.tmp\n*.log\n")), self.DECLARED)
        self.refuses("task files or HEAD changed during test: .gitignore", *self.gate())

    def test_a_new_gitignore_counts_only_in_an_old_folder(self):
        self.begin_price(leaves(("made/app/.gitignore", b"dist/\n"), ("made/app/main.js", b"x")))
        self.passes(*self.gate(), ["made/app/.gitignore", "made/app/main.js"])
        self.again()
        self.begin_price(leaves(("src/.gitignore", b"!secret.tmp\n")))
        self.write("src/secret.tmp", "mine\n")
        self.refuses("src/.gitignore, src/secret.tmp", *self.gate())
        self.assert_in_place("src/secret.tmp", "src/.gitignore")

    def test_a_cache_that_ignores_itself_does_not_matter(self):
        self.begin_price(leaves("import shutil; shutil.rmtree('.old_cache', True)", (".pytest_cache/.gitignore", b"*\n"), ("x.txt", b"x")))
        self.write(".old_cache/.gitignore", "*\n")
        self.passes(*self.gate(), ["x.txt"])

    def test_the_suite_moves_nothing_then(self):
        rules, readme = (".gitignore", b"# none\n"), ("README.md", b"x")
        uncovered = [".env", ".gitignore", "notes.md", "venv/lib.py"]
        for more, text, uncommitted in ((rules, clean.PLAN, uncovered), (rules, self.DECLARED, uncovered),
                                        (readme, clean.PLAN, ["README.md", "notes.md"])):
            with self.subTest(more[0], declared=text != clean.PLAN):
                self.again()
                self.begin_price(leaves(more, ("notes.md", b"mine"), when="os.path.exists('.git/live')"), text, **self.RULES)
                for name, data in self.IGNORED.items():
                    self.write(name, data)
                self.passes(*self.gate(), [])
                (self.repo / ".git/live").touch()
                code, out = self.cli("package", self.run)
                self.assertEqual((code, sorted(out["suite"]["uncommitted"]), out["suite"]["left"]), (0, uncommitted, []), out)
                self.assert_in_place(*self.IGNORED, "notes.md")

    def test_a_refusal_after_a_move_names_file_and_folder(self):
        self.begin_price(leaves(("notes.md", b"mine"), ("price.py", b"def net(p): return 40\n")))
        code, out = self.gate()
        self.refuses("task files or HEAD changed during test: price.py", code, out)
        folder = (self.run / "logs/T1-left").resolve().as_posix()
        self.assertTrue(out["error"].endswith(f"; moved to {folder}: notes.md"), out)
        self.assertEqual((self.events("moved"), self.lying("T1")), (["moved to logs/T1-left: notes.md"], {"notes.md": b"mine"}))

    def test_a_move_that_stops_half_way_names_what_went(self):
        real = shutil.move

        def move(source, target):
            if Path(source).name == "b.txt":
                raise OSError("held")
            return real(source, target)
        for command in ("gate", "package"):
            with self.subTest(command):
                self.again()
                self.begin_price(leaves(("a.txt", b"a"), ("b.txt", b"b"), when="True" if command == "gate" else "os.path.exists('.git/live')"))
                if command == "package":
                    self.assertEqual(self.gate()[0], 0)
                    (self.repo / ".git/live").touch()
                with mock.patch("shutil.move", move):
                    code, out = self.gate() if command == "gate" else self.cli("package", self.run)
                tid = "T1" if command == "gate" else "suite"
                self.assertEqual((code, "cannot move b.txt" in out["error"]), (2, True), out)
                self.assertRegex(out["error"], rf"; moved to \S.*/logs/{tid}-left: a\.txt$")
                self.assertEqual(self.events("moved"), [f"moved to logs/{tid}-left: a.txt"])
                self.assertEqual(self.bytes_of("a.txt", "b.txt"), {"b.txt": b"b"})

    def test_two_versions_of_one_file_both_stay(self):
        self.begin_price(leaves(("notes.md", b"first"), ("same.txt", b"x"), when="net(50) == 40"))
        test = self.repo / "tests/test_price.py"
        test.write_text(test.read_text(encoding="utf-8").replace(
            "        self.assertEqual", f"        if {WITHOUT}: leave('notes.md', b'second'); leave('same.txt', b'x')\n        self.assertEqual"), encoding="utf-8")
        self.passes(*self.gate(), ["notes.md", "same.txt"])
        self.assertEqual(self.lying("T1"), {"notes.md": b"first", "notes.md.2": b"second", "same.txt": b"x"})

    def test_the_numbers_of_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, folder = Path(tmp).resolve(), Path(tmp).resolve() / "left"

            def aside(name, data):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                path.chmod(0o444)
                self.assertEqual(verify.set_aside(root, [name], folder), [name])
                self.assertFalse(path.exists())
            for name, data in (("a.md", b"1"), ("a.md", b"2"), ("a.md", b"3"), ("a.md", b"2"), ("a.md", b"1"), ("a.md/in.txt", b"4"),
                               ("a.md/in.txt", b"5"), ("b/in.txt", b"6"), ("b", b"7"), ("a.md.2", b"8")):
                aside(name, data)
            found = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
            for path in folder.rglob("*"):
                path.chmod(0o755)
            self.assertEqual(found, {"a.md": b"1", "a.md.2": b"2", "a.md.3": b"3", "a.md.4/in.txt": b"4", "a.md.4/in.txt.2": b"5",
                                     "b/in.txt": b"6", "b.2": b"7", "a.md.2.2": b"8"})


class Edits(UserCase):
    MINE = "def net(p):\n    return p  # my edit\n"

    def test_an_edit_during_the_run_without_the_change_is_kept_and_named(self):
        self.begin_price(leaves(("price.py", self.MINE.encode()), when=WITHOUT))
        code, out = self.gate()
        self.passes(code, out, [])
        self.assertEqual([len(out["kept"]), out["kept"][0].partition(" as ")[0]], [1, "price.py"])
        self.assertEqual(self.blob(out["kept"][0]) + "\n", self.MINE)
        self.assertEqual((self.repo / "price.py").read_text(encoding="utf-8"), NEW)
        self.assertEqual(build.git(self.repo, "show", "HEAD:price.py") + "\n", NEW)
        self.assertEqual((self.ledger()[0]["kept"], "kept" in out["results"][0]), (out["kept"], False))
        self.assertEqual(self.events("kept"), ["replaced later edits, kept " + out["kept"][0]])
        self.assertEqual(self.cli("status", self.run)[1]["kept"], {"T1": out["kept"]})
        self.assertRegex((self.run / "card.md").read_text(encoding="utf-8"), rf"\n- T1 Take ten off · .*: {out['kept'][0]}\n")
        self.assertEqual(self.gate()[1]["kept"], out["kept"])  # the recorded answer

    def test_the_versions_of_the_script_are_never_reported(self):
        self.write(".gitattributes", "* text=auto\n")
        self.begin_price()
        code, out = self.gate()
        self.passes(code, out, [])
        self.assertEqual((out["kept"], "kept" in self.ledger()[0], self.events("kept")), ([], False, []))
        self.again()
        self.small(build.block("T1", files="discount.py, tests/test_discount.py", run="python -m unittest discover -s tests", proof=None))
        self.write("discount.py", DISCOUNT)
        self.write("tests/test_discount.py", DISCOUNT_TEST.format("self.assertEqual(discount(200, 10), 180)"))
        out = self.gate()[1]
        self.assertIn("emptied", out["results"][0]["proof"]["reason"])
        self.assertEqual((out["passed"], out["kept"], self.events("kept")), (["T1"], [], []))

    def test_a_refusal_names_the_edit_as_well(self):
        self.begin_price(leaves(("price.py", self.MINE.encode()), ("README.md", b"x"), when=WITHOUT))
        code, out = self.gate()
        self.refuses("README.md; replaced edits, kept price.py as git blob ", code, out)
        self.assertEqual(self.blob(out["error"]) + "\n", self.MINE)

    def test_an_edit_while_a_failed_task_is_parked(self):
        self.begin_price()
        self.write("price.py", "def net(p):\n    return 1\n")
        self.assertEqual(self.gate()[0], 1)
        real = proof.put_back
        with mock.patch.object(proof, "put_back", lambda *args: (self.write("price.py", self.MINE), real(*args))[1]):
            code, out = self.gate()
        self.assertEqual((code, self.dirty(), len(out["kept"])), (1, "", 1), out)
        self.assertEqual(self.blob(out["kept"][0]) + "\n", self.MINE)

    def test_put_back_names_the_edit_even_when_another_file_fails(self):
        self.begin_price()
        blob = build.git(self.repo, "hash-object", "-w", "price.py")
        self.write("price.py", self.MINE)
        (self.repo / "taken").mkdir()
        (self.run / "removed.json").write_text("{}", encoding="utf-8")
        entry, kept = {"new": {"blob": blob, "mode": 0o644}, "old": None}, []
        with self.assertRaisesRegex(ValueError, "taken"):
            proof.put_back(str(self.repo), self.run, {"task": "T1", "files": {"price.py": entry, "taken": entry}}, kept)
        self.assertEqual((len(kept), self.events("kept")), (1, ["replaced later edits, kept " + kept[0]]))


class OwnFolder(UserCase):
    FILES = ".vafer/build/2026-12-26-old/spec.md", ".vafer/build/2026-12-28-bug/debug.md", ".vafer/brainstorm/x/brainstorm.md"

    def test_untracked_files_there_never_count(self):
        for name in self.FILES:
            self.write(name, "mine\n")
        self.begin_price(test=leaves((".vafer/brainstorm/x/more.md", b"x")))
        build.git(self.repo, "rm", "-rq", "--cached", ".vafer")
        build.git(self.repo, "commit", "-q", "-m", "untracked again")
        before = self.bytes_of(*self.FILES)
        self.assertEqual(self.cli("start", self.run, self.run / "plan.md", self.repo)[1]["unfinished"], ["price.py", "tests/test_price.py"])
        code, out = self.gate()
        self.assertEqual((code, out.get("passed"), out["left"], out["stray"]), (0, ["T1"], [], []), out)
        self.write("src/t2.py", "x = 1\n")
        self.assertEqual(self.gate("T2")[0], 0)
        suite = self.cli("package", self.run)[1]
        (self.run / "review.json").write_text(json.dumps({"head": suite["head"], "findings": []}), encoding="utf-8")
        self.write(".vafer/build/2026-12-29-new/debug.md", "later\n")
        code, out = self.cli("status", self.run)
        self.assertEqual((code, out["result"], out["reasons"], out["dirty"]), (0, "PASS", [], []), out)
        self.assertEqual(self.cli("finish", self.run)[1]["dirty"], [])
        self.assertEqual(self.bytes_of(*self.FILES), before)

    def test_a_first_start_and_tracked_files_there(self):
        for name in self.FILES:
            self.write(name, "mine\n")
        code, out = self.start(clean.PLAN)
        self.assertEqual((code, out.get("unfinished")), (0, []), out)
        self.again()
        self.write(self.FILES[0], "mine\n")
        build.git(self.repo, "add", "-f", self.FILES[0])
        build.git(self.repo, "commit", "-q", "-m", "tracked")
        self.write(self.FILES[0], "edited\n")
        code, out = self.start(clean.PLAN)
        self.assertEqual((code, out.get("error")), (2, "working tree has uncommitted changes; commit or stash them first: " + self.FILES[0]))


class Hooks(UserCase):
    RUN = "python -c \"n = {{}}; exec(open('src/{0}.py').read(), n); open('.git/runs.log', 'a').write('{0}'); assert n['a'] == 1\""
    ALL = "for file in $(git ls-files '*.py'); do [ -e $file ] && sed -i 's/^a=1/a = 1/' $file; done\n:\n"

    def prepare(self, hook, *ids):
        self.small(*(build.block(tid, files=f"src/{tid.lower()}.py", run=self.RUN.format(tid.lower()), proof=None) for tid in ids))
        self.hook(hook)

    def runs(self):
        return (self.repo / ".git/runs.log").read_text(encoding="utf-8")

    def test_a_formatter_of_the_whole_project_that_stages_nothing(self):
        self.prepare(self.ALL, "T1", "T2", "T3")
        for tid in ("T1", "T2", "T3"):
            name = f"src/{tid.lower()}.py"
            before = build.git(self.repo, "rev-parse", "HEAD")
            self.write(name, "a=1\n")
            code, out = self.gate(tid)
            self.passes(code, out, [], tid)
            self.assertEqual((build.git(self.repo, "show", f"HEAD:{name}"), self.committed(), out["kept"]), ("a = 1", [name], []))
            self.assertEqual((build.git(self.repo, "rev-parse", "HEAD~1"), out["results"][0]["commit"]),
                             (before, build.git(self.repo, "rev-parse", "HEAD")))
            self.assertEqual((self.repo / name).read_text(encoding="utf-8"), "a = 1\n")
        self.assertEqual(self.runs(), "t1t1t2t2t3t3")  # each one again on what the hook wrote
        self.assertEqual(len(self.ledger()), 3)

    def test_a_hook_that_rewrites_the_file_differently_each_time(self):
        self.prepare("echo '# more' >> src/t1.py\n", "T1")
        self.write("src/t1.py", "a=1\n")
        code, out = self.gate()
        self.passes(code, out, [])
        self.assertEqual((build.git(self.repo, "show", "HEAD:src/t1.py"), self.runs()), ("a=1\n# more", "t1t1"))
        self.assertEqual((self.repo / "src/t1.py").read_text(encoding="utf-8"), "a=1\n# more\n")
        self.assertEqual(build.git(self.repo, "rev-list", "--count", f"{self.head}..HEAD"), "1")
        self.assertEqual([self.blob(x) for x in out["kept"]], ["a=1\n# more\n# more"])  # nobody can tell it from an edit

    def test_a_test_that_fails_on_what_the_hook_wrote(self):
        self.prepare("sed -i 's/a=1/a = 2/' src/t1.py\n", "T1")
        self.write("src/t1.py", "a=1\n")
        code, out = self.gate()
        self.assertEqual((code, out["results"][0]["reason"]),
                         (1, "the test does not pass on the files as a commit hook rewrote them: exit 1"), out)
        self.assertEqual((build.git(self.repo, "rev-parse", "HEAD"), self.dirty()), (self.head, "?? src/t1.py"))

    def test_a_hook_that_also_changes_a_file_outside_the_task(self):
        self.prepare("sed -i 's/a=1/a = 1/' src/t1.py; echo x >> README.md; echo x > new.txt\n", "T1")
        self.write("src/t1.py", "a=1\n")
        code, out = self.gate()
        self.assertEqual((code, out["passed"], out["left"], out["stray"]), (0, ["T1"], [], ["README.md", "new.txt"]), out)
        self.assertEqual((build.git(self.repo, "show", "HEAD:src/t1.py"), (self.repo / "src/t1.py").read_text(encoding="utf-8")),
                         ("a=1", "a=1\n"))


class Texts(unittest.TestCase):
    def test_the_briefs_say_what_left_and_kept_mean(self):
        for name in ("implement", "fix"):
            text = (briefs.BRIEFS / f"{name}.md").read_text(encoding="utf-8")
            with self.subTest(name):
                self.assertRegex(text, r"In its answer, `left` names files [^.]*, and `kept` edits [^.]* as git blobs\.")


if __name__ == "__main__":
    unittest.main()
