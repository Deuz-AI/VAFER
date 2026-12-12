"""Offline tests for the score command of skills/eval/scripts/vafer_eval.py, on cells filled by hand."""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPOSITORY = Path(__file__).resolve().parents[1]
SCRIPT = REPOSITORY / "skills" / "eval" / "scripts" / "vafer_eval.py"
sys.path.insert(0, str(SCRIPT.parent))
import vafer_eval as ve  # noqa: E402

PY = f'"{sys.executable}"'
TASK = "Read the files in {RUN} and write {RUN}/out.json."


def run_main(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = ve.main(list(map(str, argv)))
    return code, json.loads(buf.getvalue())


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write(self, name, text):
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class MetricTest(Temp):
    def value(self, **metric):
        return ve.metric(self.tmp, metric, {})

    def test_words_count_and_exists(self):
        self.write("a.md", "one two  three\nfour çay\n")
        self.assertEqual(self.value(kind="words", file="a.md"), 5)
        self.assertEqual(self.value(kind="count", file="a.md", regex=r"^\w+"), 2)
        self.assertEqual(self.value(kind="exists", file="a.md"), 1)
        self.assertEqual(self.value(kind="exists", file="b.md"), 0)
        self.assertIsNone(self.value(kind="words", file="b.md"))

    def test_one_paragraph_in_three_sections_is_one_repeated_group(self):
        para = "the quick brown fox jumps over the lazy dog near the old stone bridge today"
        text = (f"# Title\n\n## One\nalpha beta gamma. {para} delta.\n\n## Two\n{para}\n\nepsilon zeta\n\n"
                f"## Three\nsomething else first. {para}\n\n## Four\nnothing shared here at all, just words.\n")
        self.write("r.md", text)
        self.assertEqual(self.value(kind="repeats", file="r.md"), 1)
        self.assertEqual(self.value(kind="repeats", file="r.md", n=20), 0)
        self.write("s.md", f"{para}\n\n{para}\n## Only\n{para}\n")  # text before the first section is not a section
        self.assertEqual(self.value(kind="repeats", file="s.md"), 0)

    def test_json_number_list_length_and_each_agg(self):
        doc = {"total": 7.5, "items": [1, 2, 3], "flag": True,
               "scores": [{"id": 1, "score": 3}, {"id": 2, "score": 5}, {"id": 3, "score": 3}, {"id": 4}]}
        self.write("s.json", json.dumps(doc))
        cases = {("total", None): 7.5, ("items", None): 3, ("scores.*.score", None): 3, 
                 ("scores.*.score", "len"): 3, ("scores.*.score", "distinct"): 2,
                 ("scores.*.score", "mean"): 11 / 3, ("scores.*.score", "min"): 3, ("scores.*.score", "max"): 5,
                 ("scores.*.id", "distinct"): 4, ("missing.path", None): None, ("missing.path", "mean"): None}
        for (path, agg), want in cases.items():
            with self.subTest(path=path, agg=agg):
                metric = {"kind": "json", "file": "s.json", "path": path, **({"agg": agg} if agg else {})}
                got = self.value(**metric)
                self.assertIsNone(got) if want is None else self.assertAlmostEqual(got, want)
        self.write("bad.json", "{not json")
        self.assertIsNone(self.value(kind="json", file="bad.json", path="x"))

    def agg(self, values, agg):
        self.write("v.json", json.dumps({"rows": [{"score": v} for v in values]}))
        return self.value(kind="json", file="v.json", path="rows.*.score", agg=agg)

    def test_json_stdev_is_the_spread_of_the_values_and_0_when_they_are_equal(self):
        self.assertEqual(self.agg([4, 4, 4, 4], "stdev"), 0)
        self.assertAlmostEqual(self.agg([1, 3], "stdev"), 1)  # the spread of these values, not of a sample
        self.assertAlmostEqual(self.agg([1, 2, 3, 4, 5], "stdev"), 2 ** 0.5)
        self.assertEqual(self.agg([7], "stdev"), 0)
        self.assertIsNone(self.agg([], "stdev"))

    def test_json_range_is_max_minus_min(self):
        self.assertEqual(self.agg([3, 1, 5, 2], "range"), 4)
        self.assertEqual(self.agg([2.5, 2.5], "range"), 0)
        self.assertIsNone(self.agg([], "range"))

    def test_json_mode_share_is_the_share_of_the_most_common_value(self):
        self.assertEqual(self.agg([1, 1, 2, 3], "mode_share"), 0.5)
        self.assertEqual(self.agg([4, 4, 4, 4], "mode_share"), 1)
        self.assertEqual(self.agg([1, 2, 3, 4, 5], "mode_share"), 0.2)
        self.assertIsNone(self.agg([], "mode_share"))

    def test_cmd_placeholders_name_the_spec_folder_the_python_and_the_clean_fixture(self):
        spec = self.write("spec/spec.json", "{}")
        self.write("spec/probe.py", "import sys\nprint(len(open(sys.argv[1], encoding='utf-8').readlines()))\n")
        self.write("run/fixture/items.md", "1. stone\n2. leaf\n3. hill\n")
        state = {"spec_file": spec.as_posix()}
        places = ve.places(self.tmp / "run", state)
        cmd = '{PYTHON} "{SPEC}/probe.py" "{FIXTURE}/items.md"'
        self.assertEqual(ve.metric(self.tmp, {"kind": "cmd", "cmd": cmd}, {}, places), 3)
        self.assertEqual(places["{SPEC}"], spec.parent.resolve().as_posix())
        self.assertEqual(places["{FIXTURE}"], (self.tmp / "run" / "fixture").resolve().as_posix())
        with mock.patch.object(ve.sys, "executable", "C:/Program Files/Python/python.exe"):
            self.assertEqual(ve.places(self.tmp / "run", state)["{PYTHON}"], '"C:/Program Files/Python/python.exe"')
        with mock.patch.object(ve.sys, "executable", "/usr/bin/python3"):
            self.assertEqual(ve.places(self.tmp / "run", state)["{PYTHON}"], "/usr/bin/python3")

    def test_cmd_last_number_exit_code_and_timeout(self):
        self.write("n.txt", "x")
        self.assertEqual(self.value(kind="cmd", cmd=f'{PY} -c "print(3); print(\'got 41.5 ok\')"'), 41.5)
        self.assertEqual(self.value(kind="cmd", cmd=f'{PY} -c "import os; print(len(os.listdir()))"'), 1)
        self.assertIsNone(self.value(kind="cmd", cmd=f'{PY} -c "print(\'none\')"'))
        self.assertEqual(self.value(kind="cmd", value="exit", cmd=f'{PY} -c "import sys; sys.exit(3)"'), 3)
        with mock.patch.object(ve, "CMD_LIMIT", 1):
            self.assertIsNone(self.value(kind="cmd", cmd=f'{PY} -c "import time; time.sleep(4); print(9)"'))

    def test_marks_become_minutes(self):
        marks = {"start": "2026-12-04T10:00:00Z", "end": "2026-12-04T10:02:30Z"}
        self.assertEqual(ve.metric(self.tmp, {"kind": "minutes"}, marks), 2.5)
        self.assertIsNone(ve.metric(self.tmp, {"kind": "minutes"}, {"start": marks["start"]}))


class PermutationTest(unittest.TestCase):
    def test_exact_values(self):
        low, high = [1, 2, 3, 4, 5], [6, 7, 8, 9, 10]
        self.assertEqual(ve.perm_p(low, high), 1 / 252)
        self.assertEqual(ve.perm_p(high, low, -1), 1 / 252)
        self.assertEqual(ve.perm_p(high, low), 1.0)
        self.assertEqual(ve.perm_p([4, 4, 4], [4, 4, 4]), 1.0)
        self.assertEqual(ve.perm_p([], [1, 2, 3]), 1.0)


class ScoreTest(Temp):
    """Three arms of five cells. Each cell writes out.json {"value": target, "kept": guard}."""

    def prep(self, reps=5, control=True, extra=()):
        src = self.tmp / "src"
        self.write("src/fixture/items.md", "1. stone\n2. leaf\n")
        self.write("src/briefs/old.md", "Rank the items.\n")
        self.write("src/briefs/new.md", "Rank the items, largest first.\n")
        arms = [{"name": "old", "brief": "briefs/old.md", "effort": "low"},
                {"name": "new", "brief": "briefs/new.md", "effort": "low"}]
        spec = {"name": "size ranks", "fixture": "fixture", "task": TASK, "reps": reps, "outputs": ["out.json"],
                "arms": ([{"name": "control", "effort": "low"}] if control else []) + arms,
                "metrics": [{"name": "value", "kind": "json", "file": "out.json", "path": "value", "role": "target",
                             "better": "higher", "pass": 6},
                            {"name": "kept", "kind": "json", "file": "out.json", "path": "kept", "role": "guard",
                             "better": "higher"},
                            {"name": "time", "kind": "minutes", "role": "guard", "better": "lower",
                             "tolerance": 100}, *extra],
                "compare": ["old", "new"]}
        self.write("src/spec.json", json.dumps(spec))
        code, out = run_main("prep", src / "spec.json", self.tmp / "run")
        self.assertEqual(code, 0, out)
        self.run_dir = self.tmp / "run"
        return {cid: c["arm"] for cid, c in ve.load_cells(self.run_dir)["cells"].items()}

    def fill(self, values, kept=None, end=True, skip=()):
        """values: {arm: [target per rep]}; kept: {arm: [guard per rep]} (default 10)."""
        cells = ve.load_cells(self.run_dir)["cells"]
        for cid, info in cells.items():
            if cid in skip:
                continue
            arm, rep = info["arm"], info["rep"]
            cell = self.run_dir / "cells" / cid
            doc = {"value": values[arm][rep - 1], "kept": (kept or {}).get(arm, [10] * 8)[rep - 1]}
            (cell / "out.json").write_text(json.dumps(doc), encoding="utf-8")
            marks = {"start": "2026-12-04T10:00:00Z"}
            if end:
                marks["end"] = f"2026-12-04T10:0{rep}:00Z"
            (cell / ".mark").write_text(json.dumps(marks), encoding="utf-8")

    def score(self):
        code, out = run_main("score", self.run_dir)
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ok"])
        return out, json.loads((self.run_dir / "scores.json").read_text(encoding="utf-8"))

    LOW, HIGH = [1, 2, 3, 4, 5], [6, 7, 8, 9, 10]

    def test_adopt(self):
        self.prep()
        self.fill({"control": self.LOW, "old": self.LOW, "new": self.HIGH})
        out, scores = self.score()
        self.assertEqual(out["verdict"], "ADOPT")
        self.assertEqual(scores["verdict"], "ADOPT")
        self.assertEqual(out["line"], "vafer:eval ADOPT · value 3 → 8 (p 0.004) · 15/15 cells · control fails")
        self.assertEqual(out["line"], ve.status_line(scores))
        self.assertEqual(scores["tests"]["value"]["p_better"], round(1 / 252, 6))
        self.assertEqual(scores["arms"]["new"]["metrics"]["value"]["mean"], 8)
        self.assertEqual(scores["arms"]["control"]["metrics"]["value"]["pass_rate"], 0)
        self.assertEqual(scores["arms"]["new"]["metrics"]["value"]["pass_rate"], 1)
        self.assertEqual(scores["arms"]["old"]["metrics"]["time"]["mean"], 3)
        self.assertTrue(all(c["valid"] for c in scores["cells"].values()))
        self.assertTrue((self.run_dir / "eval.md").is_file())

    def test_a_cmd_metric_in_the_spec_gets_its_placeholders_filled(self):
        self.write("src/probe.py", "import sys\nprint(len(open(sys.argv[1], encoding='utf-8').readlines()) * 10)\n")
        probe = {"name": "probe", "kind": "cmd", "cmd": '{PYTHON} "{SPEC}/probe.py" "{FIXTURE}/items.md"',
                 "role": "guard", "better": "higher"}
        self.prep(extra=[probe])
        self.fill({"control": self.LOW, "old": self.LOW, "new": self.HIGH})
        (self.run_dir / "fixture" / "items.md").write_text("1. stone\n2. leaf\n3. hill\n", encoding="utf-8")
        _, scores = self.score()  # the clean copy is read, not the cell's two lines, so its third line counts
        self.assertEqual({c["values"]["probe"] for c in scores["cells"].values()}, {30})

    def test_keep_old_when_the_difference_is_noise(self):
        self.prep()
        self.fill({"control": self.LOW, "old": [3, 5, 4, 6, 5], "new": [4, 5, 3, 6, 5]})
        out, scores = self.score()
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertGreater(scores["tests"]["value"]["p_better"], 0.05)

    def test_keep_old_when_a_guard_breaks(self):
        self.prep()
        self.fill({"control": self.LOW, "old": self.LOW, "new": self.HIGH},
                  kept={"control": [10] * 5, "old": [10] * 5, "new": [7, 8, 7, 8, 7]})
        out, scores = self.score()
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertTrue(scores["tests"]["kept"]["broken"])
        self.assertFalse(scores["tests"]["time"]["broken"])
        self.assertIn("kept", out["line"])

    def test_nothing_to_fix_when_the_control_passes_and_new_is_no_better_than_it(self):
        self.prep()
        self.fill({"control": [6, 7, 8, 9, 5], "old": self.LOW, "new": self.HIGH})
        out, scores = self.score()
        self.assertEqual(out["verdict"], "NOTHING TO FIX")
        self.assertEqual(scores["arms"]["control"]["metrics"]["value"]["pass_rate"], 0.8)
        self.assertGreater(scores["tests"]["value"]["p_vs_control"], 0.05)
        self.assertTrue(out["line"].endswith("control passes"), out["line"])

    def test_a_passing_control_does_not_stop_a_new_brief_that_beats_it(self):
        self.prep()
        self.fill({"control": [6] * 5, "old": [6] * 5, "new": [10, 11, 12, 13, 14]})
        out, scores = self.score()
        self.assertEqual(out["verdict"], "ADOPT", out)
        self.assertEqual(scores["tests"]["value"]["p_vs_control"], round(1 / 252, 6))
        self.assertNotIn("p_vs_control", scores["tests"]["kept"])  # only targets are tested against the control
        self.assertIn("old is not better than the control on value", out["flags"])
        self.assertIn("control passes", out["line"])
        report = (self.run_dir / "eval.md").read_text(encoding="utf-8")
        self.assertIn("| p worse | p vs control | broken |", report)
        self.assertIn("| 0.003968 | 1.0 | 0.003968 | - |", report)  # p better, p worse, p vs control, broken

    def test_no_control_flag_when_old_beats_the_control(self):
        self.prep()
        self.fill({"control": self.LOW, "old": self.HIGH, "new": self.HIGH})
        out, _ = self.score()
        self.assertFalse([f for f in out["flags"] if "control" in f], out["flags"])

    def test_status_line_numbers_have_three_significant_digits(self):
        for x, text in ((0.3522, "0.352"), (0.2826, "0.283"), (12.3456, "12.3"), (0, "0"), (671, "671"),
                        (1234.2, "1234"), (3.0, "3"), (0.5, "0.5"), (None, "-"), (99.97, "100"), (0.00001234,
                                                                                                 "0.0000123")):
            with self.subTest(x):
                self.assertEqual(ve.sig3(x), text)
        self.prep()
        self.fill({"control": self.LOW, "old": [0.3522] * 5, "new": [671] * 5})
        out, _ = self.score()
        self.assertIn("value 0.352 → 671 (p", out["line"])

    def test_an_exit_code_metric_raises_no_spread_flag(self):
        self.write("src/odd.py", "import json, sys\nsys.exit(int(json.load(open('out.json'))['value']) % 2)\n")
        odd = {"name": "odd", "kind": "cmd", "cmd": '{PYTHON} "{SPEC}/odd.py"', "value": "exit", "role": "guard",
               "better": "lower"}
        self.prep(extra=[odd])
        self.fill({"control": self.LOW, "old": [1, 9, 1, 9, 2], "new": self.HIGH})
        out, scores = self.score()
        self.assertGreater(scores["arms"]["old"]["metrics"]["odd"]["spread"], 0.3)
        self.assertFalse([f for f in out["flags"] if f.startswith("spread") and "odd" in f], out["flags"])
        self.assertTrue([f for f in out["flags"] if f.startswith("spread") and "old value" in f], out["flags"])

    def test_too_few_valid_cells(self):
        arms = self.prep()
        olds = sorted(c for c, a in arms.items() if a == "old")
        self.fill({"control": self.LOW, "old": self.LOW, "new": self.HIGH}, skip=olds[:2])
        (self.run_dir / "cells" / olds[2] / ".mark").write_text('{"start": "2026-12-04T10:00:00Z"}', encoding="utf-8")
        out, scores = self.score()
        self.assertEqual(out["verdict"], "TOO FEW")
        self.assertEqual(scores["arms"]["old"]["valid"], 2)
        self.assertEqual([c for c in sorted(scores["cells"]) if not scores["cells"][c]["valid"]], olds[:3])
        self.assertIn("3 cells lost: " + ", ".join(olds[:3]), out["flags"])
        self.assertIn("12/15 cells", out["line"])

    def test_a_cell_without_an_end_mark_or_an_output_is_not_valid(self):
        arms = self.prep()
        self.fill({"control": self.LOW, "old": self.LOW, "new": self.HIGH})
        first, second = sorted(c for c, a in arms.items() if a == "new")[:2]
        (self.run_dir / "cells" / first / ".mark").write_text('{"start": "2026-12-04T10:00:00Z"}', encoding="utf-8")
        (self.run_dir / "cells" / second / "out.json").unlink()
        _, scores = self.score()
        self.assertEqual((scores["cells"][first]["valid"], scores["cells"][second]["valid"]), (False, False))
        self.assertEqual(scores["arms"]["new"]["valid"], 3)

    def test_without_a_control_there_is_no_gate(self):
        self.prep(control=False)
        self.fill({"old": [6, 7, 8, 9, 6], "new": [6, 7, 8, 9, 6]})
        out, _ = self.score()
        self.assertEqual(out["verdict"], "KEEP OLD")
        self.assertNotIn("control", out["line"])

    def test_a_changed_fixture_and_a_wide_spread_are_flagged(self):
        self.prep()
        self.fill({"control": self.LOW, "old": [1, 9, 1, 9, 2], "new": self.HIGH})
        (self.run_dir / "fixture" / "items.md").write_text("changed", encoding="utf-8")
        out, scores = self.score()
        self.assertIn("fixture changed", out["flags"])
        self.assertTrue(scores["fixture_changed"])
        self.assertTrue(any(f.startswith("spread") and "old value" in f for f in out["flags"]), out["flags"])
        self.assertIn("fixture changed", out["line"])

    def test_scoring_twice_gives_the_same_bytes(self):
        self.prep()
        self.fill({"control": self.LOW, "old": [3, 5, 4, 6, 5], "new": [4.25, 5, 3, 6, 5]})
        self.score()
        first = [(self.run_dir / n).read_bytes() for n in ("eval.md", "scores.json")]
        self.score()
        self.assertEqual(first, [(self.run_dir / n).read_bytes() for n in ("eval.md", "scores.json")])
        self.assertNotIn(b"\r\n", first[0] + first[1])
        text = first[1].decode("utf-8")
        self.assertEqual(text, json.dumps(json.loads(text), sort_keys=True, indent=1, ensure_ascii=False) + "\n")
        self.assertNotRegex(text, r"\d{4}-\d\d-\d\dT")  # no times

    def test_score_without_prep_is_refused(self):
        code, out = run_main("score", self.tmp / "nothing")
        self.assertEqual(code, 2)
        self.assertIn("prep", out["error"])


class BudgetTest(unittest.TestCase):
    def test_script_stays_small_and_uses_only_the_standard_library(self):
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 540)  # 0.3 adds the test against the control and placeholders
        mods = set()
        for line in text.splitlines():
            if line.startswith("import "):
                mods |= {m.strip().split(".")[0] for m in line[7:].split(",")}
            elif line.startswith("from "):
                mods.add(line.split()[1].split(".")[0])
        self.assertTrue(mods <= set(sys.stdlib_module_names) | {"__future__"}, mods)


if __name__ == "__main__":
    unittest.main()
