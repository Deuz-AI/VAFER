"""Offline tests for the prep command and the mark.py helper of skills/eval/scripts/vafer_eval.py."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
SKILL_DIR = REPOSITORY / "skills" / "eval"
SCRIPT = SKILL_DIR / "scripts" / "vafer_eval.py"
EXAMPLE = SKILL_DIR / "examples" / "judge-ties"
sys.path.insert(0, str(SCRIPT.parent))
import vafer_eval as ve  # noqa: E402

TASK = "Read the files in {RUN} and write {RUN}/out.json with one entry per item."
BRIEFS = {"old": "Rank the items by size.", "new": "Rank the items by size, largest first.\nKeep ties apart."}
BANNED = re.compile(r"\b(eval|test|compare|score)\b", re.I)


def run_main(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = ve.main(list(map(str, argv)))
    return code, json.loads(buf.getvalue())


class PrepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        src = self.tmp / "src"
        (src / "fixture" / "sub").mkdir(parents=True)
        (src / "fixture" / "items.md").write_text("1. stone\n2. leaf\nçay\n", encoding="utf-8")
        (src / "fixture" / "sub" / "more.txt").write_text("3. hill\n", encoding="utf-8")
        (src / "briefs").mkdir()
        for name, text in BRIEFS.items():
            (src / "briefs" / f"{name}.md").write_text(text + "\n", encoding="utf-8")
        self.src = src

    def spec(self, **changes):
        spec = {
            "name": "size ranks", "fixture": "fixture", "task": TASK, "reps": 3, "outputs": ["out.json"],
            "arms": [{"name": "control", "effort": "low"},
                     {"name": "old", "brief": "briefs/old.md", "effort": "low", "model": "sonnet"},
                     {"name": "new", "brief": "briefs/new.md", "effort": "high"}],
            "metrics": [{"name": "items", "kind": "json", "file": "out.json", "path": "items", "role": "target",
                         "better": "higher", "pass": 3},
                        {"name": "made", "kind": "exists", "file": "out.json", "role": "guard", "better": "higher"}],
            "compare": ["old", "new"],
        }
        for key, value in changes.items():
            if value is None:
                spec.pop(key)
            else:
                spec[key] = value
        path = self.src / "spec.json"
        path.write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def prep(self, run="run", **changes):
        return run_main("prep", self.spec(**changes), self.tmp / run)

    def errors(self, **changes):
        code, out = self.prep(**changes)
        self.assertEqual(code, 2)
        self.assertFalse(out["ok"])
        return [e["name"] for e in out["errors"]]

    def test_each_defect_gives_one_named_error(self):
        base = self.spec()
        arms = json.loads(base.read_text(encoding="utf-8"))["arms"]
        extra = [{"name": f"x{i}", "brief": "briefs/old.md"} for i in range(2)]
        metric = {"name": "m", "kind": "bleu", "file": "out.json", "role": "target", "better": "higher"}
        cases = {
            "missing-field": {"task": None},
            "unknown-metric-kind": {"metrics": [metric]},
            "too-many-arms": {"arms": arms + extra},
            "too-many-cells": {"arms": arms + extra[:1], "reps": 7},
            "missing-brief": {"arms": arms[:2] + [{"name": "new", "brief": "briefs/nope.md"}]},
            "missing-fixture": {"fixture": "nowhere"},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                self.assertEqual(self.errors(**changes), [name])

    def test_the_new_json_aggs_pass_the_spec_check(self):
        for i, agg in enumerate(("stdev", "range", "mode_share")):
            with self.subTest(agg):
                metric = {"name": "m", "kind": "json", "file": "out.json", "path": "items.*.n", "agg": agg,
                          "role": "target", "better": "lower"}
                code, out = self.prep(f"run{i}", metrics=[metric])
                self.assertEqual(code, 0, out)
        self.assertEqual(self.errors(metrics=[{**metric, "agg": "median"}]), ["bad-value"])

    def test_prep_copies_the_fixture_into_every_cell_and_the_clean_copy(self):
        code, out = self.prep()
        self.assertEqual(code, 0, out)
        run = self.tmp / "run"
        ids = sorted(p.name for p in (run / "cells").iterdir())
        self.assertEqual(ids, [f"c{i:02d}" for i in range(1, 10)])
        for place in [run / "fixture"] + [run / "cells" / c for c in ids]:
            self.assertEqual((place / "items.md").read_bytes(), (self.src / "fixture" / "items.md").read_bytes())
            self.assertEqual((place / "sub" / "more.txt").read_text(encoding="utf-8"), "3. hill\n")
        state = ve.load_cells(run)
        self.assertEqual(state["fixture_hash"], ve.tree_hash(self.src / "fixture"))

    def arm_map(self, run):
        return {cid: (c["arm"], c["rep"]) for cid, c in ve.load_cells(self.tmp / run)["cells"].items()}

    def test_the_cell_map_follows_the_spec_text(self):
        self.prep("a")
        self.prep("b")
        first = self.arm_map("a")
        self.assertEqual(first, self.arm_map("b"))
        self.assertEqual(sorted(first.values()), sorted((a, r) for a in ("control", "old", "new") for r in (1, 2, 3)))
        self.prep("c", name="size ranks, second round")
        self.assertNotEqual(first, self.arm_map("c"))

    def test_task_files_hold_the_brief_and_the_task_line_for_their_own_cell(self):
        self.prep()
        run = self.tmp / "run"
        for cid, (arm, _) in self.arm_map("run").items():
            cell = (run / "cells" / cid).resolve()
            text = (cell / "TASK.md").read_bytes().decode("utf-8")
            line = TASK.replace("{RUN}", cell.as_posix())
            self.assertEqual(text, (BRIEFS[arm] + "\n\n" + line if arm in BRIEFS else line) + "\n", cid)

    def test_nothing_an_agent_sees_names_an_arm_or_says_what_happens(self):
        self.prep()
        run = self.tmp / "run"
        seen = [run / "mark.py"] + sorted(run.glob("cells/*/TASK.md"))
        self.assertEqual(len(seen), 10)
        arms = re.compile(r"\b(control|old|new)\b", re.I)
        for path in seen:
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(BANNED.search(text), path)
            self.assertIsNone(arms.search(text), path)
        names = [p.name for p in run.rglob("*") if not p.is_relative_to(run / "fixture")]
        self.assertFalse([n for n in names if BANNED.search(n.replace("_", " ").replace(".", " "))])

    def test_printed_args_hold_one_entry_per_cell(self):
        code, out = self.prep()
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ok"])
        args = out["args"]
        self.assertEqual(set(args), {"run", "python", "web", "cells", "script"})
        self.assertEqual(args["run"], (self.tmp / "run").resolve().as_posix())
        self.assertEqual(args["script"], SCRIPT.resolve().as_posix())  # the pairs runner needs it
        self.assertTrue(Path(args["script"]).is_absolute() and args["script"].endswith("/vafer_eval.py"))
        self.assertNotIn("\\", args["script"])
        self.assertEqual((args["python"], args["web"]), (sys.executable, False))
        arms = self.arm_map("run")
        effort = {"control": "low", "old": "low", "new": "high"}
        model = {"control": None, "old": "sonnet", "new": None}
        self.assertEqual(args["cells"], [{"id": cid, "effort": effort[arms[cid][0]], "model": model[arms[cid][0]]}
                                         for cid in sorted(arms)])
        self.assertEqual((out["cells"], out["est_agents"]), (9, 9))
        self.assertGreater(out["est_minutes"], 0)

    def test_est_tokens_is_60000_per_agent(self):
        code, out = self.prep()
        self.assertEqual(code, 0, out)
        self.assertEqual(out["est_tokens"], 60000 * out["est_agents"])
        code, out = self.prep("run2", reps=5)
        self.assertEqual((out["cells"], out["est_agents"], out["est_tokens"]), (15, 15, 60000 * 15))

    def test_est_minutes_follow_the_highest_effort_and_web(self):
        low = [{"name": "control", "effort": "low"}, {"name": "old", "brief": "briefs/old.md", "effort": "low"},
               {"name": "new", "brief": "briefs/new.md", "effort": "low"}]
        cases = {"low": ({"arms": low}, 1), "high": ({}, 4), "web": ({"arms": low, "web": True}, 4)}
        for i, (name, (changes, minutes)) in enumerate(cases.items()):
            with self.subTest(name):
                code, out = self.prep(f"run{i}", **changes)
                self.assertEqual((code, out["est_minutes"]), (0, minutes), out)

    def test_brief_and_task_line_placeholders_are_filled_and_spec_paths_normalised(self):
        (self.src / "briefs" / "new.md").write_text(
            'Back up {RUN}/items.md first.\nRun {PYTHON} "{SPEC}/../x/y.py" on it.\n', encoding="utf-8")
        self.prep(task="Read {RUN}/items.md; the notes are in {SPEC}/notes.md.")
        run, spec_dir = self.tmp / "run", Path(ve.load_cells(self.tmp / "run")["spec_file"]).parent
        exe = f'"{sys.executable}"' if " " in sys.executable else sys.executable
        tool = Path(os.path.normpath(spec_dir.parent / "x" / "y.py")).as_posix()
        for cid, (arm, _) in self.arm_map("run").items():
            cell = (run / "cells" / cid).resolve().as_posix()
            text = (run / "cells" / cid / "TASK.md").read_bytes().decode("utf-8")
            line = f"Read {cell}/items.md; the notes are in {spec_dir.as_posix()}/notes.md.\n"
            self.assertTrue(text.endswith(line), text)
            self.assertNotRegex(text, r"\{(RUN|PYTHON|SPEC)\}|\.\.")
            if arm == "new":
                self.assertIn(f'Back up {cell}/items.md first.\nRun {exe} "{tool}" on it.', text)

    def mark_text(self, cell, what):
        p = subprocess.run([sys.executable, str(self.tmp / "run" / "mark.py"), str(cell), what],
                           capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode("utf-8")

    def mark(self, cell, what):  # the JSON line; a start prints the task text after it
        return json.loads(self.mark_text(cell, what).splitlines()[0])

    def test_start_prints_the_task_text_after_its_json_line_and_a_second_start_still_restores(self):
        self.prep()
        cid = next(c for c, (arm, _) in sorted(self.arm_map("run").items()) if arm == "new")  # its brief is not ASCII
        cell = self.tmp / "run" / "cells" / cid
        task = (cell / "TASK.md").read_bytes().decode("utf-8")
        for round_ in (1, 2):  # the second start puts the folder back first, then prints the task again
            with self.subTest(round=round_):
                out = self.mark_text(cid, "start").replace("\r\n", "\n")
                line, _, rest = out.partition("\n")
                self.assertEqual(set(json.loads(line)), {"ok", "cell", "start"})
                self.assertEqual(rest, "\n" + task)
                self.assertEqual((cell / "TASK.md").read_bytes().decode("utf-8"), task)
                self.assertFalse((cell / "out.json").exists())
                (cell / "out.json").write_text("{}", encoding="utf-8")
                (cell / "TASK.md").write_text("gone", encoding="utf-8")
        self.assertEqual(self.mark_text(cid, "end").replace("\r\n", "\n").count("\n"), 1)  # an end: JSON only

    def test_mark_writes_start_and_end_and_a_second_start_resets_the_cell(self):
        self.prep()
        cell = self.tmp / "run" / "cells" / "c04"
        task = (cell / "TASK.md").read_bytes()
        self.assertEqual(set(self.mark("c04", "start")), {"ok", "cell", "start"})
        self.assertEqual(set(json.loads((cell / ".mark").read_text(encoding="utf-8"))), {"start"})
        (cell / "out.json").write_text("{}", encoding="utf-8")
        (cell / "items.md").write_text("changed", encoding="utf-8")
        (cell / "sub" / "more.txt").unlink()
        self.mark(cell, "end")  # a cell path works as well as its id
        marks = json.loads((cell / ".mark").read_text(encoding="utf-8"))
        self.assertEqual(set(marks), {"start", "end"})
        self.assertRegex(marks["end"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        (cell / "TASK.md").write_text("gone", encoding="utf-8")
        self.mark(cell.as_posix(), "start")
        self.assertFalse((cell / "out.json").exists())
        self.assertEqual((cell / "items.md").read_bytes(), (self.src / "fixture" / "items.md").read_bytes())
        self.assertTrue((cell / "sub" / "more.txt").is_file())
        self.assertEqual((cell / "TASK.md").read_bytes(), task)
        self.assertEqual(set(json.loads((cell / ".mark").read_text(encoding="utf-8"))), {"start"})

    def test_prep_refuses_a_run_that_has_started(self):
        self.prep()
        self.mark("c01", "start")
        code, out = self.prep()
        self.assertEqual(code, 2)
        self.assertIn("started", out["error"])

    def test_usage_text_names_each_command_and_its_output(self):
        for part in ("prep <spec> <run>", "mark.py <cell> start|end", "score <run>", "est_agents", "est_tokens",
                     "cells.json", "{SPEC}", "{PYTHON}", "{FIXTURE}", "mode_share", "script", "measured",
                     "p_vs_control"):
            self.assertIn(part, ve.__doc__)


class ExampleTest(unittest.TestCase):
    def test_the_example_spec_passes_prep(self):
        tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        code, out = run_main("prep", EXAMPLE / "spec.json", tmp / "run")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["cells"], 15)
        self.assertEqual({c["effort"] for c in out["args"]["cells"]}, {"low"})
        spec = json.loads((EXAMPLE / "spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["outputs"], ["scores.json"])
        self.assertEqual(sorted(a["name"] for a in spec["arms"]), ["control", "new", "old"])
        main = next(m for m in spec["metrics"] if m["role"] == "target")
        self.assertEqual((main["kind"], main["agg"], main["better"]), ("json", "mode_share", "lower"))
        self.assertIn("pass", main)
        old = (EXAMPLE / "briefs" / "old.md").read_text(encoding="utf-8").strip()
        new = (EXAMPLE / "briefs" / "new.md").read_text(encoding="utf-8")
        self.assertTrue(new.startswith(old.split("\n\n")[0]))
        self.assertIn("judgeBrief", json.dumps(spec))
        ideas = re.findall(r"^\d+\. ", (EXAMPLE / "fixture" / "ideas.md").read_text(encoding="utf-8"), re.M)
        self.assertTrue(40 <= len(ideas) <= 50, len(ideas))


if __name__ == "__main__":
    unittest.main()
