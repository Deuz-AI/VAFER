"""status writes card.md: one row per requirement with its evidence, then what is still open."""
from __future__ import annotations

import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import re
import unittest

import test_build as build
import vafer_card as card
import vafer_plan as plan

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
SUITE = "python -m unittest discover -s tests"
SPEC = """# Discount

## Acceptance

- AC1: discount(200, 10) returns 180.
- AC2: A negative percent raises ValueError.
"""
PLAN = f"""Goal: Add a discount helper
Suite: {SUITE}
Spec: spec.md

## T1: Add the helper
Files: discount.py, tests/test_discount.py
Covers: AC1, AC2
Run: {SUITE} -p test_discount.py
Do: Test it, then write it.

## T2: Check the input
Files: discount.py, tests/test_input.py
Needs: T1
Covers: AC2
Run: {SUITE} -p test_input.py
Do: Test it, then write it.

## T3: Describe it
Files: docs/discount.md
Run: {build.OK}
Proof: exempt: docs only
Do: Write it.
"""
HELPER = "def discount(price, percent):\n    return price * (100 - percent) // 100\n"
CHECKED = HELPER.replace(":\n", ":\n    if percent < 0:\n        raise ValueError(percent)\n", 1)
CASE = "import unittest\nfrom discount import discount\n\n\nclass Case(unittest.TestCase):\n    def test_it(self):\n        "
WORK = {"T1": {"discount.py": HELPER, "tests/test_discount.py": CASE + "self.assertEqual(discount(200, 10), 180)\n"},
        "T2": {"discount.py": CHECKED, "tests/test_input.py": CASE + "self.assertRaises(ValueError, discount, 1, -1)\n"},
        "T3": {"docs/discount.md": "Discounts\n"}}
CRITERIA = {"AC1": {"met": True, "evidence": "tests/test_discount.py:7 compares 180"},
            "AC2": {"met": True, "evidence": "tests/test_input.py:9"}}
FINDING = {"file": "discount.py", "line": 3, "severity": "low", "claim": "The rounding is not documented.", "evidence": "//"}
CARD = """# Add a discount helper

**PASS** · 3/3 tasks · suite pass · 2/2 criteria · 2/2 tests proven · `{T3}`

| Requirement | Task | Without the change | Commit | Review |
|---|---|---|---|---|
| **AC1** discount(200, 10) returns 180. | T1 Add the helper | the test fails | `{T1}` | tests/test_discount.py:7 compares 180 |
| **AC2** A negative percent raises ValueError. | T1 Add the helper, T2 Check the input | the test fails | `{T1}`, `{T2}` | tests/test_input.py:9 |
| none | T3 Describe it | exempt: docs only | `{T3}` | |

## Open points

- low · discount.py:3 · The rounding is not documented.
- T3 Describe it · exempt: docs only
"""


class RunTest(build.RepoCase):
    """The card of a real run of three tasks."""

    def build(self, *tasks):
        self.run.mkdir(parents=True)
        (self.run / "spec.md").write_text(SPEC, encoding="utf-8")
        code, out = self.start(PLAN)
        self.assertEqual(code, 0, out)
        for tid in tasks:
            for name, text in WORK[tid].items():
                self.write(name, text)
            code, out = self.cli("gate", self.run, "--tasks", tid)
            self.assertEqual(code, 0, out)
        self.head = self.cli("package", self.run)[1]["head"]
        self.commits = {e["task"]: e["commit"][:7] for e in self.ledger()}

    def status(self, expected, **review):
        if review:
            record = {"head": self.head, "findings": [], "declined": [], **review}
            (self.run / "review.json").write_text(json.dumps(record), encoding="utf-8")
        out = self.cli("status", self.run)[1]
        self.assertEqual(out.get("result"), expected, out)
        self.assertEqual(out["card"], str(self.run.resolve() / "card.md"))
        return out, (self.run / "card.md").read_bytes().decode("utf-8")

    def assert_points(self, text, reasons):
        points = text.split("\n## Open points\n\n")[1].splitlines()
        self.assertEqual(points[:len(reasons)], ["- " + reason for reason in reasons])

    def test_a_finished_run(self):
        self.build("T1", "T2", "T3")
        self.assertEqual(self.commits["T3"], self.head[:7])
        text = self.status("PASS", criteria=CRITERIA, findings=[FINDING])[1]
        self.assertEqual(text, CARD.format(**self.commits))
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")

        broken = {**CRITERIA, "AC1": {"met": False, "evidence": "discount(200, 10) returns 20"}}
        out, text = self.status("FAIL", criteria=broken)
        self.assertIn("| not met: discount(200, 10) returns 20 |\n", text)
        self.assertIn("**FAIL** · 3/3 tasks · suite pass · 1/2 criteria · ", text)
        self.assertNotIn("The rounding", text)  # written anew on every call
        self.assert_points(text, out["reasons"])

        out, text = self.status("INCOMPLETE", criteria={"AC1": CRITERIA["AC1"]}, declined=["AC2: no time"])
        self.assertIn("`{T1}`, `{T2}` | not verified |\n".format(**self.commits), text)
        self.assertIn("- not judged · AC2: no time\n", text)
        self.assert_points(text, out["reasons"])

        out, text = self.status("INCOMPLETE", criteria=CRITERIA, head="old")  # says nothing about this commit
        self.assertEqual(text.count("| not verified |"), 2)
        self.assertNotIn("compares 180", text)

        (self.run / "spec.md").unlink()
        text = self.status("INCOMPLETE")[1]
        self.assertIn("| **AC1** | T1 Add the helper | not built | | not verified |\n", text)

    def test_an_unfinished_run_lists_every_reason(self):
        self.build("T1")
        out, text = self.status("INCOMPLETE")
        self.assertGreater(len(out["reasons"]), 1)
        self.assert_points(text, out["reasons"])
        self.assertIn("**INCOMPLETE** · 1/3 tasks · suite pass · 0/2 criteria · 1/2 tests proven · ", text)
        self.assertIn("| T1 Add the helper, T2 Check the input | T1: the test fails, T2: not built "
                      "| `{T1}` | not verified |\n".format(**self.commits), text)
        self.assertIn("| none | T3 Describe it | not built | | |\n", text)

    def test_a_run_from_an_older_version_stays_clean(self):
        self.assertEqual(self.start(build.plan(build.block("T1", proof=None, run="python src/t1.py")))[0], 0)
        self.write("src/t1.py", "assert True\n")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T1")[0], 0)
        self.head = self.cli("package", self.run)[1]["head"]
        entry = self.ledger()[-1]
        del entry["proof"]
        (self.run / "ledger.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
        ignore = self.run / ".gitignore"
        self.assertIn("/card.md\n", ignore.read_text(encoding="utf-8"))
        ignore.write_text(ignore.read_text(encoding="utf-8").replace("/card.md\n", ""), encoding="utf-8")
        for _ in range(2):  # the card of the first call must not make the tree dirty for the second
            text = self.status("PASS", criteria={})[1]
            self.assertIn(f"| none | T1 Step | not recorded | `{self.head[:7]}` | |\n", text)
            self.assertIn("- T1 Step · not recorded\n", text)
        self.assertEqual(build.git(self.repo, "status", "--porcelain", "-uall"), "")


FAILS = "the test fails without the change, but on no assertion: "


def spellings(path):
    """How a path can stand in a text."""
    slashes = Path(path).as_posix()
    found = [slashes, str(path), slashes.replace("/", "\\"), slashes.replace("/", "\\\\")]
    return found + ([x.swapcase() for x in found] + ["/" + slashes.replace(":", "", 1)] if os.name == "nt" else [])


class PublicTest(build.RepoCase):
    """A task that only adds a constant leaves its proof weak, with a line of the test output as the reason."""

    def test_the_card_keeps_paths_output_and_mentions_to_itself(self):
        self.write("settings.py", "NAME = 'x'\n")
        build.git(self.repo, "add", "-A")
        build.git(self.repo, "commit", "-q", "-m", "before")
        code, out = self.start(build.plan(build.block("T1", "Add LIMIT for @media", files="settings.py, tests/test_limit.py", proof=None,
                                                      run=f"{SUITE} -p test_limit.py"),
                                          header=f"Goal: Use @media rules and @tanstack/query\nSuite: {SUITE}"))
        self.assertEqual(code, 0, out)
        self.write("settings.py", "NAME = 'x'\nLIMIT = 3\n")
        self.write("tests/test_limit.py", "import unittest\nfrom settings import LIMIT\n\n\nclass Case(unittest.TestCase):\n"
                                          "    def test_it(self):\n        self.assertEqual(LIMIT, 3)\n")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual(code, 0, out)
        reason = self.ledger()[-1]["proof"]["reason"]
        self.assertTrue(reason.startswith(FAILS + "ImportError: cannot import name 'LIMIT' from 'settings' ("), reason)

        head = self.cli("package", self.run)[1]["head"]
        root, home = self.repo.resolve(), Path.home()
        claim = " and ".join([*(f"{x}/src/a.py" for x in spellings(root)), *(f"{x}/notes" for x in spellings(home)), "a@b.example"])
        for proof in ({}, {"T1": {"met": True, "evidence": f"{root / 'settings.py'}:2, read {reason}"}}):
            (self.run / "review.json").write_text(json.dumps({
                "head": head, "declined": [str(home)], "proof": proof, "criteria": {},
                "findings": [{**FINDING, "file": "settings.py", "line": 2, "claim": claim}]}), encoding="utf-8")
            out = self.cli("status", self.run)[1]
            self.assertEqual(out["result"], "PASS" if proof else "INCOMPLETE", out)
            self.assertEqual(out["proof"]["weak"], {"T1": reason})
            self.assertEqual(reason in "".join(out["reasons"]), not proof)
            card_text = (self.run / "card.md").read_text(encoding="utf-8")
            unescaped = re.sub(r"\\([\\`|*_<])", r"\1", card_text)
            for path in spellings(root) + spellings(home):
                for text in (card_text, unescaped):
                    self.assertNotIn(path.casefold(), text.casefold())
            self.assertNotIn("cannot import name", card_text)
            for log in (self.run / "logs").glob("*.log"):
                for line in filter(None, map(str.strip, log.read_text(encoding="utf-8").splitlines()[1:])):
                    if len(line) > 5:
                        self.assertNotIn(line, unescaped)
            self.assertIn(f"| T1 Add LIMIT for `@media` | not proven: {FAILS}ImportError | ", card_text)
            self.assertTrue(card_text.startswith("# Use `@media` rules and `@tanstack/query`\n"), card_text)
            self.assertIn(" · settings.py:2 · " + " and ".join(["src/a.py"] * len(spellings(root)) + ["~/notes"] * len(spellings(home))
                                                               + ["a@b.example"]) + "\n", card_text)
            self.assertIn("- not judged · ~\n", card_text)
        self.assertIn(f"| settings.py:2, read {FAILS}ImportError |\n", card_text)
        with redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(build.vb.main(["brief", str(self.run), "review"]), 0)
        self.assertIn(reason, printed.getvalue())


def rendered(*titles, covers=(), texts=None, review=None, met=(), **report):
    """A card from plain data: tasks T1, T2 and so on, all built and proven unless the report says otherwise."""
    ids = [f"T{n}" for n, _ in enumerate(titles, 1)]
    state = {"goal": report.pop("goal", "Goal"), "criteria": list(texts or {}),
             "repo": report.pop("repo", None), "tasks": [{"id": tid, "title": title, "covers": list(covers)} for tid, title in zip(ids, titles)]}
    proof = {"proven": [], "weak": {}, "exempt": {}, "unrecorded": [], **report.pop("proof", {"proven": ids})}
    report = {"result": "PASS", "done": ids, "suite": "pass", "review": "current", "reasons": [], "findings": [],
              "criteria": {"met": list(met), "total": len(texts or {})}, "proof": proof, "head": "f" * 40, **report}
    return card.render(state, report, texts or {}, review or {},
                       {tid: [{"commit": tid[1] * 40}] for tid in ids}, len(ids))


def cells(row):
    """Split a table row as GitHub does: a backslash escapes the character after it."""
    return [c.strip() for c in re.findall(r"((?:\\.|[^|\\])*)\|", row)[1:]]


class RenderTest(unittest.TestCase):
    def test_nothing_open_and_no_spec(self):
        self.assertEqual(rendered("One", "Two"), """# Goal

**PASS** · 2/2 tasks · suite pass · 2/2 tests proven · `fffffff`

| Requirement | Task | Without the change | Commit | Review |
|---|---|---|---|---|
| none | T1 One | the test fails | `1111111` | |
| none | T2 Two | the test fails | `2222222` | |
""")

    def test_weak_and_exempt_tasks_are_open_points_with_the_reviewers_word(self):
        proof = {"weak": {"T1": "no tests ran without the change"}, "exempt": {"T2": "refactor"}}
        text = rendered("One", "Two", proof=proof)
        self.assertIn("| none | T1 One | not proven: no tests ran without the change | `1111111` | |\n", text)
        self.assertTrue(text.endswith("\n## Open points\n\n- T1 One · not proven: no tests ran without the change\n"
                                      "- T2 Two · exempt: refactor\n"), text)
        said = {"proof": {"T1": {"met": True, "evidence": "tests/test_x.py:3 compares"}, "T2": {"met": False, "evidence": "b.py"}}}
        text = rendered("One", "Two", proof=proof, review=said)
        self.assertIn("| `1111111` | tests/test_x.py:3 compares |\n", text)
        self.assertIn("- T1 One · not proven: no tests ran without the change · tests/test_x.py:3 compares\n", text)
        self.assertIn("- T2 Two · exempt: refactor · not met: b.py\n", text)

    def test_different_proofs_in_one_row_name_their_task(self):
        text = rendered("One", "Two", covers=["AC1"], texts={"AC1": "Works."}, proof={"proven": ["T1"], "exempt": {"T2": "docs"}})
        self.assertIn("| T1 One, T2 Two | T1: the test fails, T2: exempt: docs | `1111111`, `2222222` | not verified |\n", text)

    def test_no_text_breaks_the_table(self):
        nasty = "a | b \\| c\r\n# d `e` `g|h` or `i` ``f` <!-- <details> *i* \u2028 | __init__.py test_x `"
        text = rendered(nasty, covers=["AC1"], texts={"AC1": nasty}, met=["AC1"], goal=nasty, reasons=[nasty],
                        findings=[{**FINDING, "claim": nasty}], proof={"weak": {"T1": nasty}},
                        review={"criteria": {"AC1": {"met": True, "evidence": nasty}}})
        lines = text.splitlines()
        self.assertEqual(len(lines), 13, text)
        self.assertEqual([len(cells(line)) for line in lines[4:7]], [5, 5, 5], text)
        row = cells(lines[6])
        plain = lambda cell: re.sub(r"\\(.)", r"\1", cell)  # noqa: E731
        self.assertEqual(plain(row[4]), " ".join(nasty.split()))
        self.assertIn(" `e` ", row[4])  # inline code stays code
        self.assertIn(r" \`g\|h\` or `i` ", row[4])
        self.assertIn(r"\<!-- \<details> \*i\*", row[4])
        self.assertIn(r"\_\_init\_\_.py test_x", row[4])

    def test_a_weak_reason_ends_with_the_name_of_the_error(self):
        end = "; with a, b emptied the test did not run to its end"
        secret = "sqlalchemy.exc.OperationalError: cannot connect to postgresql://app:S3cret@db/prod"
        for reason, shown in ((FAILS + secret, FAILS + "sqlalchemy.exc.OperationalError"),
                              (FAILS + secret + end, FAILS + "sqlalchemy.exc.OperationalError" + end),
                              (FAILS + "ValueError: a; with S3cret in it" + end, FAILS + "ValueError" + end),
                              (FAILS + "Error [ERR_MODULE_NOT_FOUND]: Cannot find module 'S3cret'", FAILS + "Error [ERR_MODULE_NOT_FOUND]"),
                              (FAILS + "error[E0432]: unresolved import `S3cret`", FAILS + "error[E0432]"),
                              (FAILS + "S3cret: no such thing", FAILS[:-2]), (FAILS + "S3cret" + end, FAILS[:-2] + end),
                              (FAILS + "exit 3", FAILS + "exit 3"), ("no tests ran without the change", "no tests ran without the change")):
            with self.subTest(reason):
                text = rendered("One", proof={"weak": {"T1": reason}}, reasons=[f"a reviewer has to read the test of T1 ({reason})"])
                self.assertEqual(text.count("S3cret"), 0, text)
                self.assertIn(f"\n- a reviewer has to read the test of T1 ({shown})\n- T1 One · not proven: {shown}\n", text)
                self.assertIn(f"| T1 One | not proven: {shown} | ", text)
        text = rendered("One", proof={"weak": {"T1": FAILS + secret}}, review={"declined": ["it says " + secret]})
        self.assertIn("- not judged · it says sqlalchemy.exc.OperationalError\n", text)

    def test_paths_of_the_project_become_relative(self):
        for repo, there, elsewhere in (("D:\\work\\my app", r"d:\WORK/my app", r"D:\work\my app-2\x"), ("/srv/my.app", "/srv/my.app", "/srv/my.app2/x")):
            for text, shown in (("{}/src/a.py:3 is wrong", "src/a.py:3 is wrong"), ("see {}.", "see the project folder."), ("({}/)", "(the project folder/)"),
                                ("in {}\\src\\deep\\a.py, too", "in src/deep/a.py, too"), ("`{}/.gitignore`", "`.gitignore`"),
                                ("{}/app/[slug]/p.ts", "app/[slug]/p.ts")):
                with self.subTest(text, repo=repo):
                    self.assertIn(f"\n- {shown}\n", rendered("One", repo=repo, reasons=[text.format(there)]))
            self.assertIn(elsewhere.replace("\\", "\\\\"), rendered("One", repo=repo, reasons=[elsewhere]))

    def test_no_text_mentions_anybody(self):
        for text, shown in (("@media", "`@media`"), ("(@a-b, @c.d('x')).", "(`@a-b`, `@c.d`('x'))."), ("@tanstack/query.", "`@tanstack/query`."),
                            ("pkg@1.2 a@b.example", "pkg@1.2 a@b.example"), ("`@media` stays", "`@media` stays"),
                            ("x/@types/node", "x/`@types/node`"), ("`@a | @b`", r"\``@a` \| `@b`\`"), ("*@me*", r"\*`@me`\*"), ("_@me_", r"\_`@me_`"),
                            ("a @ b", "a @ b")):
            with self.subTest(text):
                self.assertIn(f"\n- {shown}\n", rendered("One", reasons=[text]))

    def test_turkish_text_survives(self):
        text = rendered("Başlık ğüşiöçıİ", covers=["AC1"], texts={"AC1": "Boş ay yalnız başlığı yazar."}, goal="Dışa aktarım")
        self.assertIn("# Dışa aktarım\n", text)
        self.assertIn("| **AC1** Boş ay yalnız başlığı yazar. | T1 Başlık ğüşiöçıİ |", text)

    def test_malformed_review_entries_do_not_stop_the_card(self):
        for item in ("fine", None, {"met": True}, {"met": True, "evidence": 3}):
            with self.subTest(item):
                text = rendered("One", covers=["AC1"], texts={"AC1": "Works."}, review={"criteria": {"AC1": item}, "proof": {"T1": item}},
                                findings=[{"file": "a.py", "line": 1}])
                self.assertIn("| not verified |\n", text)
                self.assertIn("- a.py:1\n", text)


class CriterionTest(unittest.TestCase):
    def test_texts_and_ids_come_from_the_same_lines(self):
        spec = "- AC1: One.\n```\nAC9: example\n```\n### **AC2** - Two.\n1. ac3: Üç.\n"
        self.assertEqual(plan.criterion_texts(spec), {"AC1": "One.", "AC2": "Two.", "AC3": "Üç."})
        self.assertEqual(plan.acceptance_ids(spec, self.fail), list(plan.criterion_texts(spec)))


if __name__ == "__main__":
    unittest.main()
