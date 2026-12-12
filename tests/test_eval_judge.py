"""Offline tests for the judge metric of skills/eval/scripts/vafer_eval.py: the pairs command, the sign test and the
verdict rules, on run folders filled by hand."""

from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPT = REPOSITORY / "skills" / "eval" / "scripts" / "vafer_eval.py"
sys.path.insert(0, str(SCRIPT.parent))
import vafer_eval as ve  # noqa: E402

TASK = "Read {RUN}/text.md and write {RUN}/out.md, a clearer version of it."
QUESTION = "Which version would a busy reader follow more easily? Do not compare the facts, only how it reads."
BANNED = re.compile(r"\b(eval|test|compare|score)\b", re.I)
ARMS = re.compile(r"\b(control|old|new)\b", re.I)
JUDGE = {"name": "readability", "kind": "judge", "role": "target", "file": "out.md", "question": QUESTION,
         "effort": "high"}
WORDS = {"name": "words", "kind": "words", "file": "out.md", "role": "guard", "better": "higher", "tolerance": 0.25}


def run_main(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = ve.main(list(map(str, argv)))
    return code, json.loads(buf.getvalue())


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.src = self.tmp / "src"
        (self.src / "fixture").mkdir(parents=True)
        (self.src / "fixture" / "text.md").write_text("The bridge was built in 1932 by the town.\n", encoding="utf-8")
        (self.src / "briefs").mkdir()
        (self.src / "briefs" / "old.md").write_text("Leave the text as it is.\n", encoding="utf-8")
        (self.src / "briefs" / "new.md").write_text("Make each sentence short.\n", encoding="utf-8")
        self.run_dir = self.tmp / "run"

    def prep(self, metrics=(JUDGE, WORDS), reps=5, control=False, run="run"):
        arms = [{"name": "old", "brief": "briefs/old.md", "effort": "low"},
                {"name": "new", "brief": "briefs/new.md", "effort": "low"}]
        spec = {"name": "bridge text", "fixture": "fixture", "task": TASK, "reps": reps, "outputs": ["out.md"],
                "arms": ([{"name": "control", "effort": "low"}] if control else []) + arms,
                "metrics": list(metrics), "compare": ["old", "new"]}
        (self.src / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        return run_main("prep", self.src / "spec.json", self.tmp / run)

    def fill(self, words=None, skip=()):
        """Every cell writes out.md with its arm and rep in it; words: {arm: word count} (default 6)."""
        for cid, info in ve.load_cells(self.run_dir)["cells"].items():
            if cid in skip:
                continue
            cell, arm, rep = self.run_dir / "cells" / cid, info["arm"], info["rep"]
            n = (words or {}).get(arm, 6)
            (cell / "out.md").write_text(f"text {arm} {rep} " + "w " * (n - 3), encoding="utf-8")
            marks = {"start": "2026-12-04T10:00:00Z", "end": f"2026-12-04T10:0{rep}:00Z"}
            (cell / ".mark").write_text(json.dumps(marks), encoding="utf-8")

    def ready(self, **kw):
        code, out = self.prep(**kw)
        self.assertEqual(code, 0, out)
        self.fill()
        code, out = run_main("pairs", self.run_dir)
        self.assertEqual(code, 0, out)
        return out

    def book(self):
        return json.loads((self.run_dir / "judges.json").read_text(encoding="utf-8"))["judges"]

    def vote(self, choose):
        """choose(jid, entry) gives an arm, 'tie', 'A', 'B' or None (no verdict.json)."""
        for jid, e in self.book().items():
            pick = choose(jid, e)
            if pick is None:
                continue
            prefer = pick if pick in ("A", "B", "tie") else "A" if e["A"] == pick else "B"
            (self.run_dir / "judges" / jid / "verdict.json").write_text(
                json.dumps({"prefer": prefer, "why": "short"}), encoding="utf-8")

    def score(self):
        code, out = run_main("score", self.run_dir)
        self.assertEqual(code, 0, out)
        return out, json.loads((self.run_dir / "scores.json").read_text(encoding="utf-8"))

    def by_pair(self, outcomes):
        """outcomes[pair - 1] is a pair of picks, one for the folder with old as A, one for new as A."""
        self.vote(lambda jid, e: outcomes[e["pair"] - 1][e["A"] == "new"])

    # pairs

    def test_pairs_makes_two_folders_per_pair_with_a_and_b_swapped(self):
        out = self.ready()
        self.assertEqual(out["pairs"], 5)
        self.assertEqual(out["judges"], [{"id": f"j{i:02d}", "effort": "high", "model": None} for i in range(1, 11)])
        book, cells = self.book(), ve.load_cells(self.run_dir)["cells"]
        self.assertEqual(sorted(book), [f"j{i:02d}" for i in range(1, 11)])
        for pair in range(1, 6):
            two = [e for e in book.values() if e["pair"] == pair]
            self.assertEqual(sorted((e["A"], e["B"]) for e in two), [("new", "old"), ("old", "new")])
        for jid, e in book.items():
            folder = self.run_dir / "judges" / jid
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["A.md", "B.md", "TASK.md"])
            for side in ("A", "B"):
                want = f"text {e[side]} {e['pair']} "
                self.assertTrue((folder / f"{side}.md").read_text(encoding="utf-8").startswith(want), jid)
            self.assertEqual(e["metric"], "readability")
        rep_of = {cid: (c["arm"], c["rep"]) for cid, c in cells.items()}
        self.assertTrue(all(rep_of[Path(e["from"]["A.md"]).parent.name] == (e["A"], e["pair"]) for e in book.values()))

    def test_no_judge_task_names_an_arm_or_says_what_happens(self):
        self.ready(control=True)
        tasks = sorted(self.run_dir.glob("judges/*/TASK.md"))
        self.assertEqual(len(tasks), 10)
        for path in tasks:
            text = path.read_text(encoding="utf-8")
            self.assertIn(QUESTION, text)
            self.assertIn("verdict.json", text)
            rest = text.replace(QUESTION, "")
            self.assertIsNone(BANNED.search(rest), path)
            self.assertIsNone(ARMS.search(rest), path)
        self.assertIsNone(ARMS.search((self.run_dir / "mark.py").read_text(encoding="utf-8")))

    def test_pairs_follow_the_reps_of_the_valid_cells_only(self):
        self.prep()
        lost = next(c for c, i in ve.load_cells(self.run_dir)["cells"].items() if i["arm"] == "new" and i["rep"] == 2)
        self.fill(skip=[lost])
        code, out = run_main("pairs", self.run_dir)
        self.assertEqual((code, out["pairs"], len(out["judges"])), (0, 4, 8))
        self.assertTrue(all(Path(e["from"]["B.md" if e["A"] == "old" else "A.md"]).parent.name != lost
                            for e in self.book().values()))

    def test_pairs_without_a_judge_metric_gives_an_empty_list(self):
        self.prep(metrics=[{**WORDS, "role": "target"}])
        self.fill()
        code, out = run_main("pairs", self.run_dir)
        self.assertEqual((code, out), (0, {"ok": True, "judges": [], "pairs": 5}))

    def test_mark_works_on_a_judge_folder(self):
        self.ready()
        folder = self.run_dir / "judges" / "j03"
        before = {n: (folder / n).read_bytes() for n in ("A.md", "B.md", "TASK.md")}
        for round_ in (1, 2):
            p = subprocess.run([sys.executable, str(self.run_dir / "mark.py"), "j03", "start"], capture_output=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            line, _, rest = p.stdout.decode("utf-8").replace("\r\n", "\n").partition("\n")
            self.assertEqual(json.loads(line)["cell"], "j03")
            self.assertEqual(rest, "\n" + before["TASK.md"].decode("utf-8"))
            self.assertEqual({n: (folder / n).read_bytes() for n in before}, before)
            self.assertFalse((folder / "verdict.json").exists())
            (folder / "verdict.json").write_text("{}", encoding="utf-8")
            (folder / "A.md").write_text("changed", encoding="utf-8")
        p = subprocess.run([sys.executable, str(self.run_dir / "mark.py"), str(folder), "end"], capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(set(json.loads((folder / ".mark").read_text(encoding="utf-8"))), {"start", "end"})

    # score

    def test_both_folders_for_new_win_a_split_is_inconsistent_and_a_tie_is_a_tie(self):
        self.ready()
        self.by_pair([("new", "new"), ("A", "A"), ("tie", "new"), ("old", "old"), ("new", "new")])
        _, scores = self.score()
        t = scores["tests"]["readability"]
        self.assertEqual({k: t[k] for k in ("pairs", "wins_new", "wins_old", "ties", "inconsistent")},
                         {"pairs": 5, "wins_new": 2, "wins_old": 1, "ties": 1, "inconsistent": 1})
        self.assertEqual(t["positions"], {"first": 6, "second": 3})  # 67%: no flag
        self.assertEqual(t["p_new"], 0.5)  # 2 or more of 3: 4/8
        self.assertEqual(t["p_old"], 0.875)

    def test_five_wins_of_five_give_p_one_in_32_and_adopt(self):
        self.ready()
        self.vote(lambda jid, e: "new")
        out, scores = self.score()
        self.assertEqual(scores["tests"]["readability"]["p_new"], 0.03125)
        self.assertEqual(out["verdict"], "ADOPT")
        self.assertIn("readability 5–0 (0 inconsistent, p 0.031)", out["line"])
        self.assertEqual(out["line"], ve.status_line(scores))
        report = (self.run_dir / "eval.md").read_text(encoding="utf-8")
        self.assertIn("| readability | target | 5 | 5 | 0 | 0 | 0 | 0.0312 | 1 |", report)

    def test_four_wins_and_one_loss_keep_the_old(self):
        self.ready()
        self.vote(lambda jid, e: "old" if e["pair"] == 3 else "new")
        out, scores = self.score()
        self.assertEqual(scores["tests"]["readability"]["p_new"], 0.1875)
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertIn("readability 4–1", out["line"])
        self.assertFalse([f for f in out["flags"] if "short of p" in f])

    def test_four_wins_and_one_inconsistent_pair_are_too_few(self):
        self.ready()
        self.by_pair([("new", "new")] * 4 + [("A", "A")])
        out, scores = self.score()
        self.assertEqual(scores["tests"]["readability"]["p_new"], 0.0625)
        self.assertEqual(out["verdict"], "TOO FEW")
        self.assertIn("readability: new won 4 of 5 pairs and lost none, short of p ≤ 0.05; prep again with more reps",
                      out["flags"])
        self.assertTrue(out["line"].startswith("vafer:eval TOO FEW · readability 4–0 (1 inconsistent, p 0.062)"))
        self.assertEqual(scores["flags"], out["flags"])

    def test_three_wins_and_two_ties_are_too_few(self):
        self.ready()
        self.by_pair([("new", "new")] * 3 + [("tie", "tie")] * 2)
        out, _ = self.score()
        self.assertEqual(out["verdict"], "TOO FEW")
        self.assertIn("readability: new won 3 of 5 pairs and lost none, short of p ≤ 0.05; prep again with more reps",
                      out["flags"])

    def test_two_wins_and_three_ties_keep_the_old(self):
        self.ready()
        self.by_pair([("new", "new")] * 2 + [("tie", "tie")] * 3)
        out, _ = self.score()
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertFalse([f for f in out["flags"] if "short of p" in f])

    def test_an_undecided_judge_with_a_broken_guard_keeps_the_old(self):
        self.ready()
        self.fill(words={"old": 9, "new": 5})
        self.by_pair([("new", "new")] * 4 + [("A", "A")])
        out, scores = self.score()
        self.assertTrue(scores["tests"]["words"]["broken"])
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertFalse([f for f in out["flags"] if "short of p" in f])

    def test_five_wins_for_old_break_a_judge_guard(self):
        self.ready(metrics=[{**WORDS, "role": "target", "tolerance": 0}, {**JUDGE, "role": "guard"}])
        self.fill(words={"old": 5, "new": 9})
        self.vote(lambda jid, e: "old")
        out, scores = self.score()
        self.assertEqual(scores["tests"]["words"]["p_better"], round(1 / 252, 6))
        self.assertTrue(scores["tests"]["readability"]["broken"])
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertIn("guard readability broken", out["line"])

    def test_eight_of_ten_verdicts_for_the_second_text_raise_the_position_flag(self):
        self.ready()
        self.vote(lambda jid, e: "A" if jid in ("j01", "j02") else "B")
        out, scores = self.score()
        self.assertIn("judges favoured the second text in 8 of 10 verdicts", out["flags"])
        self.assertEqual(scores["tests"]["readability"]["positions"], {"first": 2, "second": 8})

    def test_no_position_flag_below_six_verdicts_or_seventy_percent(self):
        self.ready()
        self.vote(lambda jid, e: "new")
        out, _ = self.score()
        self.assertFalse([f for f in out["flags"] if "favoured" in f])

    def test_a_judge_folder_without_a_verdict_is_lost_and_its_pair_left_out(self):
        self.ready()
        self.vote(lambda jid, e: None if jid == "j03" else "new")
        out, scores = self.score()
        t = scores["tests"]["readability"]
        self.assertEqual((t["pairs"], t["wins_new"], t["lost"]), (4, 4, ["j03"]))
        self.assertEqual(t["p_new"], 0.0625)
        self.assertIn("1 judge folders lost: j03", out["flags"])

    def test_scoring_twice_gives_the_same_bytes(self):
        self.ready()
        self.by_pair([("new", "new"), ("A", "A"), ("tie", "new"), ("old", "old"), ("new", "B")])
        self.score()
        first = [(self.run_dir / n).read_bytes() for n in ("eval.md", "scores.json")]
        self.score()
        self.assertEqual(first, [(self.run_dir / n).read_bytes() for n in ("eval.md", "scores.json")])

    def test_sign_test_exact_values(self):
        self.assertEqual(ve.sign_p(5, 5), 1 / 32)
        self.assertEqual(ve.sign_p(4, 5), 6 / 32)
        self.assertEqual(ve.sign_p(0, 0), 1.0)
        self.assertEqual(ve.sign_p(0, 3), 1.0)

    # prep

    def test_a_judge_metric_with_three_reps_passes_prep_with_a_warning(self):
        code, out = self.prep(reps=3)
        self.assertEqual(code, 0, out)
        self.assertTrue(out["args"]["judge"])
        self.assertEqual(len(out["warnings"]), 1)
        self.assertIn("5", out["warnings"][0])
        self.assertEqual(out["est_agents"], 6 + 1 + 6)  # cells, the runner, 2 folders per pair
        self.assertEqual(out["est_tokens"], 60000 * 13)  # 60,000 per agent, judge folders alike
        self.assertEqual(out["est_minutes"], 1 + 4)  # low cells, then the high judges, which cover the runner
        code, out = self.prep(reps=4, run="run4")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["warnings"], ["a judge metric needs 5 reps or more: fewer than 5 pairs can never reach "
                                           "p <= 0.05"])
        code, out = self.prep(reps=5, run="run5")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["est_agents"], 10 + 1 + 10)
        self.assertEqual(out["est_tokens"], 60000 * 21)

    def test_five_to_seven_reps_warn_how_many_pairs_may_miss_and_eight_do_not(self):
        for reps, room in ((5, 0), (6, 1), (7, 2)):
            with self.subTest(reps=reps):
                code, out = self.prep(reps=reps, run=f"run{reps}")
                self.assertEqual(code, 0, out)
                self.assertEqual(out["warnings"], [f"with {reps} reps a judge metric decides only when at most {room} "
                                                   "pairs are ties, inconsistent or lost; 8 reps leave room for three"])
        code, out = self.prep(reps=8, run="run8")
        self.assertEqual((code, out["warnings"]), (0, []))
        code, out = self.prep(metrics=[{**WORDS, "role": "target"}], reps=5, run="plain")
        self.assertEqual((code, out["warnings"]), (0, []))

    def test_a_spec_without_a_judge_metric_has_no_judge_in_its_args(self):
        code, out = self.prep(metrics=[{**WORDS, "role": "target"}])
        self.assertEqual(code, 0, out)
        self.assertFalse(out["args"].get("judge", False))
        self.assertEqual((out["est_agents"], out["warnings"]), (10, []))
        self.assertEqual((out["est_tokens"], out["est_minutes"]), (60000 * 10, 1))

    def test_the_spec_check_knows_the_judge_kind(self):
        bad = {"no question": {**JUDGE, "question": ""}, "a better": {**JUDGE, "better": "higher"},
               "bad effort": {**JUDGE, "effort": "max"}, "not an output": {**JUDGE, "file": "other.md"}}
        for name, metric in bad.items():
            with self.subTest(name):
                code, out = self.prep(metrics=[metric])
                self.assertEqual(code, 2, out)
                self.assertEqual(len(out["errors"]), 1, out)

    def test_usage_text_names_the_pairs_command(self):
        for part in ("pairs <run>", "judges.json", "verdict.json", "judge (file, question", "TOO FEW", "undecided",
                     "8 reps"):
            self.assertIn(part, ve.__doc__)


if __name__ == "__main__":
    unittest.main()
