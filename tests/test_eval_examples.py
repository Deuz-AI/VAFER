"""Offline tests for the two examples of skills/eval: judge-ties and editor-readability."""

from __future__ import annotations

import io
import json
import re
import shlex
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
EXAMPLES = SKILL_DIR / "examples"
TIES, EDITOR = EXAMPLES / "judge-ties", EXAMPLES / "editor-readability"
sys.path.insert(0, str(SCRIPT.parent))
import vafer_eval as ve  # noqa: E402

# a light rephrase of the section: every number, citation and source stays with its sentence
REPHRASE = (
    ("Bir sistem iki yoldan yüksek riskli sayılır.", "Bir sistem iki yolla yüksek riskli kabul edilir."),
    ("Madde 6(3) bir istisna tanır.", "Madde 6(3) bir istisna getirir."),
    ("Nihai kılavuzun yayımlandığına dair bir kayıt bulunamadı.",
     "Nihai kılavuzun yayımlandığını gösteren bir kayıt bulunamadı."),
    ("Uyumlaştırılmış standartlar, uygunluk karinesi sağlar ama gönüllüdür [12].",
     "Uyumlaştırılmış standartlar gönüllüdür ama uygunluk karinesi sağlar [12]."),
)
FIGURE = ("19 Mayıs 2026", "21 Mayıs 2026")


def run_main(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = ve.main(list(map(str, argv)))
    return code, json.loads(buf.getvalue())


def stamp(folder: Path) -> None:  # what mark.py start and end leave behind
    (folder / ".mark").write_text(json.dumps({"start": "2026-12-04T10:00:00Z", "end": "2026-12-04T10:03:00Z"}),
                                  encoding="utf-8")


class ExampleSpecTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_both_example_specs_pass_prep_with_no_errors_or_warnings(self):
        for example, cells in ((TIES, 15), (EDITOR, 16)):
            with self.subTest(example.name):
                code, out = run_main("prep", example / "spec.json", self.tmp / example.name)
                self.assertEqual(code, 0, out)
                self.assertEqual((out["cells"], out["warnings"]), (cells, []))
                self.assertEqual({c["effort"] for c in out["args"]["cells"]}, {"low"})

    def test_judge_ties_measures_clustering(self):
        spec = json.loads((TIES / "spec.json").read_text(encoding="utf-8"))
        by = {m["name"]: m for m in spec["metrics"]}
        target = next(m for m in spec["metrics"] if m["role"] == "target")
        self.assertEqual((target["agg"], target["better"], target["pass"]), ("mode_share", "lower", 0.4))
        self.assertTrue(any(m["agg"] == "stdev" and m["better"] == "higher" and m["role"] == "target"
                            for m in by.values()))
        guard = next(m for m in spec["metrics"] if m["role"] == "guard")
        self.assertEqual((guard["path"], guard["agg"]), ("scores.*.score", "len"))
        self.assertIn("judgeBrief", json.dumps(spec))
        old = (TIES / "briefs" / "old.md").read_text(encoding="utf-8").strip()
        new = (TIES / "briefs" / "new.md").read_text(encoding="utf-8")
        self.assertTrue(new.startswith(old.split("\n\n")[0]))
        self.assertIn("a third of the ideas", new)

    def test_the_ideas_fixture_is_one_flat_numbered_list_without_totals(self):
        text = (TIES / "fixture" / "ideas.md").read_text(encoding="utf-8")
        ids = [int(n) for n in re.findall(r"^(\d+)\. \S.* — \S", text, re.M)]
        self.assertTrue(40 <= len(ids) <= 50, len(ids))
        self.assertEqual(ids, list(range(1, len(ids) + 1)))
        self.assertEqual(re.findall(r"[(\[]\s*\d+\s*[)\]]\s*$", text, re.M), [])
        self.assertEqual(re.findall(r"^#{2,} ", text, re.M), [])

    def test_editor_readability_spec(self):
        spec = json.loads((EDITOR / "spec.json").read_text(encoding="utf-8"))
        self.assertEqual((spec["compare"], spec["reps"], spec["outputs"]), (["asis", "editor"], 8, ["section.md"]))
        self.assertEqual(sorted(a["name"] for a in spec["arms"]), ["asis", "editor"])
        by = {m["name"]: m for m in spec["metrics"]}
        self.assertEqual((by["readability"]["kind"], by["readability"]["role"]), ("judge", "target"))
        self.assertEqual((by["facts"]["kind"], by["facts"]["value"], by["facts"]["tolerance"]), ("cmd", "exit", 0))
        self.assertEqual((by["words"]["role"], by["words"]["tolerance"]), ("guard", 0.25))
        self.assertIn("editBrief", json.dumps(spec))
        self.assertEqual((EDITOR / "fixture" / "style.md").read_bytes(),
                         (REPOSITORY / "skills" / "research" / "references" / "style.md").read_bytes())
        self.assertTrue((REPOSITORY / "skills" / "research" / "scripts" / "vafer_check.py").is_file())
        self.assertNotIn("{RUN}", (EDITOR / "briefs" / "asis.md").read_text(encoding="utf-8"))
        self.assertIn("4 of 5", spec["about"])
        self.assertIn("lost none", spec["about"])
        self.assertIn("8 reps", spec["about"])

    def test_editor_readability_preps_16_cells_and_33_agents(self):
        code, out = run_main("prep", EDITOR / "spec.json", self.tmp / "run")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["cells"], out["est_agents"], out["warnings"]), (16, 33, []))


class EditorTaskTest(unittest.TestCase):
    """The prepared TASK.md of the editor arm holds the editor's own backup and diff steps, with real paths."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.run_dir = self.tmp / "run"
        code, out = run_main("prep", EDITOR / "spec.json", self.run_dir)
        self.assertEqual(code, 0, out)
        cells = ve.load_cells(self.run_dir)["cells"]
        self.editor = next(c for c, i in cells.items() if i["arm"] == "editor")
        self.asis = next(c for c, i in cells.items() if i["arm"] == "asis")

    def task(self, cid):
        return (self.run_dir / "cells" / cid / "TASK.md").read_text(encoding="utf-8")

    def diff_line(self, text):
        line = next((ln for ln in text.splitlines() if "DIFF =" in ln), None)
        self.assertIsNotNone(line, text)
        return line.split("DIFF =", 1)[1].strip()

    def test_the_editor_task_names_its_own_cell_and_a_clean_check_path(self):
        text = self.task(self.editor)
        cell = (self.run_dir.resolve() / "cells" / self.editor).as_posix()  # prep prints resolved paths
        self.assertIn(f"{cell}/orig.md", text)
        self.assertIn(f"{cell}/section.md", text)
        self.assertNotRegex(text, r"\{(RUN|PYTHON|SPEC|FIXTURE)\}")
        paths = [p for p in re.findall(r'"([^"]+)"', text) if p.endswith("vafer_check.py")]
        self.assertTrue(paths, text)
        for path in paths:
            self.assertTrue(path.endswith("skills/research/scripts/vafer_check.py"), path)
            self.assertNotIn("..", path)
            self.assertNotIn("eval", Path(path).parts)
            self.assertTrue(Path(path).is_file(), path)

    def test_the_asis_task_holds_no_diff_step(self):
        text = self.task(self.asis)
        self.assertNotIn("DIFF", text)
        self.assertNotIn("vafer_check", text)

    def test_the_diff_command_runs_and_passes_on_an_unchanged_section(self):
        cell = self.run_dir / "cells" / self.editor
        shutil.copyfile(cell / "section.md", cell / "orig.md")
        command = self.diff_line(self.task(self.editor))
        args = [a.strip('"') for a in shlex.split(command, posix=False)]  # posix=False keeps Windows backslashes
        done = subprocess.run(args, capture_output=True, cwd=self.tmp, timeout=60)
        self.assertEqual(done.returncode, 0, (command, done.stdout, done.stderr))


class EditorRunTest(unittest.TestCase):
    """prep, cells filled by hand, pairs, verdicts by hand that prefer the edited text, then score."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="vafer-bench-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def run_example(self, change_figure=False):
        run = self.tmp / "run"
        code, out = run_main("prep", EDITOR / "spec.json", run)
        self.assertEqual(code, 0, out)
        self.assertTrue(out["args"]["judge"])
        original = (run / "fixture" / "section.md").read_text(encoding="utf-8")
        edited = original
        for old, new in REPHRASE + ((FIGURE,) if change_figure else ()):
            self.assertIn(old, edited)
            edited = edited.replace(old, new)
        for cid, info in ve.load_cells(run)["cells"].items():
            cell = run / "cells" / cid
            if info["arm"] == "editor":
                (cell / "section.md").write_text(edited, encoding="utf-8")
            stamp(cell)
        code, out = run_main("pairs", run)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["pairs"], len(out["judges"])), (8, 16))
        for folder in sorted((run / "judges").iterdir()):
            a = (folder / "A.md").read_text(encoding="utf-8")
            prefer = "B" if a == original else "A"  # the judge prefers the edited text, in either order
            (folder / "verdict.json").write_text(json.dumps({"prefer": prefer, "why": "shorter sentences"}),
                                                 encoding="utf-8")
            stamp(folder)
        code, out = run_main("score", run)
        self.assertEqual(code, 0, out)
        return out, json.loads((run / "scores.json").read_text(encoding="utf-8"))

    def test_a_rephrase_that_keeps_every_figure_is_adopted(self):
        out, scores = self.run_example()
        self.assertEqual(out["verdict"], "ADOPT", out)
        self.assertEqual(out["valid"], 16)
        t = scores["tests"]["readability"]
        self.assertEqual((t["pairs"], t["wins_new"], t["wins_old"], t["inconsistent"]), (8, 8, 0, 0))
        self.assertAlmostEqual(t["p_new"], 1 / 256, places=6)
        self.assertEqual((scores["tests"]["facts"]["old"], scores["tests"]["facts"]["new"]), (0, 0))
        self.assertFalse(scores["tests"]["facts"]["broken"])
        self.assertFalse(scores["tests"]["words"]["broken"])
        self.assertIn("readability 8–0", out["line"])
        self.assertNotIn("broken", out["line"])

    def test_a_changed_figure_breaks_the_facts_guard(self):
        out, scores = self.run_example(change_figure=True)
        facts = scores["tests"]["facts"]
        self.assertEqual((facts["old"], facts["new"]), (0, 1))
        self.assertLessEqual(facts["p_worse"], 0.05)
        self.assertTrue(facts["broken"])
        self.assertEqual(out["verdict"], "KEEP OLD", out)
        self.assertIn("guard facts broken", out["line"])


if __name__ == "__main__":
    unittest.main()
