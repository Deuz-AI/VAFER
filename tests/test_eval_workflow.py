"""Offline tests for skills/eval/workflows/eval.js, played by tests/eval_harness.js with stubbed agents."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
WORKFLOW = REPOSITORY / "skills" / "eval" / "workflows" / "eval.js"
HARNESS = REPOSITORY / "tests" / "eval_harness.js"
MAX_WORKFLOW_LINES = 200
EFFORTS = ("low", "medium", "high")
RUN = "C:/p/.vafer/bench/2026-12-04-judge-ties"
PY = "C:/Python313/python.exe"
SCRIPT = "C:/p/skills/eval/scripts/vafer_eval.py"


def cells(n, model_every=0):
    return [{"id": f"c{i:02d}", "effort": EFFORTS[i % 3],
             "model": ("opus" if model_every and i % model_every == 0 else None)} for i in range(1, n + 1)]


ARGS = {"run": RUN, "python": PY, "script": SCRIPT, "web": False, "cells": cells(6, model_every=2)}
JUDGES = [{"id": "j01", "effort": "medium", "model": None}, {"id": "j02", "effort": "medium", "model": None},
          {"id": "j03", "effort": "high", "model": "opus"}, {"id": "j04", "effort": "high", "model": "opus"}]
FORBIDDEN = re.compile(r"eval|test|compare|score", re.I)
ARM_NAMES = re.compile(r"\b(old|new|control)\b", re.I)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class EvalWorkflowTest(unittest.TestCase):
    def play(self, **scenario):
        scenario.setdefault("args", ARGS)
        out = subprocess.run(["node", str(HARNESS), str(WORKFLOW), json.dumps(scenario)], capture_output=True,
                             text=True, encoding="utf-8", check=True)
        return json.loads(out.stdout)

    def labels(self, played):
        return [c["label"] for c in played["calls"]]

    def test_missing_args_give_ok_false_and_no_agent(self):
        for args in (None, {}, {"python": PY, "cells": cells(3)}, {"run": RUN, "cells": cells(3)},
                     {"run": RUN, "python": PY}, {"run": RUN, "python": PY, "cells": []},
                     {"run": RUN, "python": PY, "cells": [{"effort": "low"}]}):
            played = self.play(args=args)
            self.assertFalse(played["result"]["ok"], args)
            self.assertIn("error", played["result"])
            self.assertEqual(played["calls"], [])

    def test_missing_script_gives_ok_false_and_no_agent(self):
        for script in (None, ""):
            args = {k: v for k, v in ARGS.items() if k != "script"}
            if script is not None:
                args["script"] = script
            for judge in (False, True):
                played = self.play(args={**args, "judge": judge})
                self.assertEqual(played["result"], {"ok": False,
                                                    "error": "args.script is missing: pass the object prep printed"})
                self.assertEqual(played["calls"], [])
        self.assertNotIn("<this skill's folder>", WORKFLOW.read_text(encoding="utf-8"))

    def test_more_than_24_cells_give_ok_false(self):
        played = self.play(args={**ARGS, "cells": cells(25)})
        self.assertFalse(played["result"]["ok"])
        self.assertEqual(played["calls"], [])
        self.assertTrue(self.play(args={**ARGS, "cells": cells(24)})["result"]["ok"])

    def test_every_cell_runs_in_one_parallel_wave_at_its_own_effort_and_model(self):
        played = self.play()
        self.assertEqual(self.labels(played), [f"run:c{i:02d}" for i in range(1, 7)])
        self.assertEqual(played["widest"], 6)
        for call, cell in zip(played["calls"], ARGS["cells"]):
            self.assertEqual(call["effort"], cell["effort"])
            self.assertEqual(call.get("model"), cell["model"])
        result = played["result"]
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["run"], result["cells"], result["lost"], result["agents"]),
                         (RUN, 6, [], 6))
        self.assertEqual(result["score"], f'{PY} "{SCRIPT}" score "{RUN}"')
        script = self.play(args={**ARGS, "script": "C:\\s\\vafer_eval.py"})["result"]["score"]
        self.assertEqual(script, f'{PY} "C:/s/vafer_eval.py" score "{RUN}"')

    def test_each_prompt_names_its_cell_and_the_mark_commands(self):
        for call in self.play()["calls"]:
            cid = call["label"].split(":")[1]
            cell = f"{RUN}/cells/{cid}"
            prompt = call["prompt"]
            self.assertIn(cell, prompt)
            self.assertNotIn("TASK.md", prompt)  # the start command prints the task
            self.assertIn("do what it prints", prompt)
            self.assertIn(f'{PY} "{RUN}/mark.py" {cid} start', prompt)
            self.assertIn(f'{PY} "{RUN}/mark.py" {cid} end', prompt)
            others = [c["id"] for c in ARGS["cells"] if c["id"] != cid]
            self.assertFalse(any(f"/cells/{o}" in prompt for o in others))

    def test_prompts_stay_neutral(self):
        for web in (False, True):
            for call in self.play(args={**ARGS, "web": web})["calls"]:
                text = call["prompt"].replace(RUN, "").replace(PY, "")
                self.assertIsNone(FORBIDDEN.search(text), text)
                self.assertIsNone(ARM_NAMES.search(text), text)
                self.assertIsNone(FORBIDDEN.search(json.dumps(call["schema"])))
        prompts = {c["prompt"].replace(c["label"].split(":")[1], "<cell>") for c in self.play()["calls"]}
        self.assertEqual(len(prompts), 1)  # the same text for every cell

    def test_web_false_forbids_web_tools(self):
        off = self.play()["calls"][0]["prompt"]
        self.assertIn("Do not use web tools", off)
        on = self.play(args={**ARGS, "web": True})["calls"][0]["prompt"]
        self.assertNotIn("Do not use web tools", on)

    def test_a_failure_is_retried_once_and_a_second_failure_is_lost(self):
        played = self.play(fail=["run:c02", "rerun:c02", "run:c05"], empty=["run:c03"])
        self.assertEqual(self.labels(played)[6:], ["rerun:c02", "rerun:c03", "rerun:c05"])
        calls = {c["label"]: c for c in played["calls"]}
        self.assertEqual(calls["rerun:c02"]["prompt"], calls["run:c02"]["prompt"])
        for cid, cell in (("c05", ARGS["cells"][4]), ("c02", ARGS["cells"][1])):
            self.assertEqual((calls["rerun:" + cid]["effort"], calls["rerun:" + cid].get("model")),
                             (cell["effort"], cell["model"]))
        result = played["result"]
        self.assertTrue(result["ok"])
        self.assertEqual(result["lost"], ["c02"])
        self.assertEqual(result["agents"], 6 + 3)

    def judged(self, **scenario):
        scenario.setdefault("args", {**ARGS, "judge": True})
        scenario.setdefault("runner", {"ok": True, "pairs": 2, "judges": JUDGES})
        return self.play(**scenario)

    def test_judge_false_runs_the_cells_only(self):
        for args in (ARGS, {**ARGS, "judge": False}):
            played = self.play(args=args)
            self.assertEqual(self.labels(played), [f"run:c{i:02d}" for i in range(1, 7)])
            self.assertNotIn("judges", played["result"])

    def test_judge_true_runs_cells_then_one_runner_then_the_judges(self):
        played = self.judged()
        labels = self.labels(played)
        self.assertEqual(labels, [f"run:c{i:02d}" for i in range(1, 7)] + ["pairs"]
                         + [f"judge:{j['id']}" for j in JUDGES])
        calls = {c["label"]: c for c in played["calls"]}
        self.assertEqual(calls["pairs"]["effort"], "low")
        self.assertIn(f'{PY} "{SCRIPT}" pairs "{RUN}"', calls["pairs"]["prompt"])
        self.assertIn("ok", calls["pairs"]["schema"]["properties"])
        for j in JUDGES:
            call = calls["judge:" + j["id"]]
            self.assertEqual((call["effort"], call.get("model")), (j["effort"], j["model"]))
            self.assertIn(f"{RUN}/judges/{j['id']}", call["prompt"])
            self.assertIn(f'{PY} "{RUN}/mark.py" {j["id"]} start', call["prompt"])
        few = self.judged(args={**ARGS, "cells": cells(2), "judge": True})
        self.assertEqual(few["widest"], len(JUDGES))  # every judge in one wave
        result = played["result"]
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["judges"], result["lost_judges"], result["agents"]),
                         (len(JUDGES), [], 6 + 1 + len(JUDGES)))

    def test_judge_prompts_stay_neutral(self):
        for call in self.judged()["calls"]:
            if call["label"] == "pairs":
                continue
            text = call["prompt"].replace(RUN, "").replace(PY, "")
            self.assertIsNone(FORBIDDEN.search(text), text)
            self.assertIsNone(ARM_NAMES.search(text), text)
            self.assertIsNone(FORBIDDEN.search(json.dumps(call["schema"])))

    def test_a_failed_judge_is_retried_once_and_a_second_failure_is_lost(self):
        played = self.judged(fail=["judge:j01", "rejudge:j01", "run:c01"], empty=["judge:j03"])
        labels = self.labels(played)
        self.assertEqual(labels[labels.index("pairs") + 1 + len(JUDGES):], ["rejudge:j01", "rejudge:j03"])
        self.assertEqual(labels.index("pairs"), 7)  # after the cells and their retry
        calls = {c["label"]: c for c in played["calls"]}
        self.assertEqual(calls["rejudge:j03"]["effort"], JUDGES[2]["effort"])
        result = played["result"]
        self.assertTrue(result["ok"])
        self.assertEqual(result["lost_judges"], ["j01"])
        self.assertEqual(result["agents"], 6 + 1 + 1 + len(JUDGES) + 2)

    def test_a_failed_runner_gives_ok_false_and_no_judge(self):
        for scenario in ({"fail": ["pairs"]}, {"runner": {"ok": False, "error": "no cells"}}):
            played = self.judged(**scenario)
            self.assertEqual(self.labels(played)[-1], "pairs")
            result = played["result"]
            self.assertFalse(result["ok"])
            self.assertIn("error", result)
            self.assertEqual((result["run"], result["cells"], result["lost"], result["agents"]), (RUN, 6, [], 7))
            self.assertIn("score", result)

    def test_workflow_is_short_and_deterministic(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), MAX_WORKFLOW_LINES)
        self.assertNotIn("Date.now", text)
        self.assertNotIn("Math.random", text)
        self.assertTrue(text.startswith("export const meta = {"))


if __name__ == "__main__":
    unittest.main()
