---
name: eval
description: Tests whether a change to one stage brief helps. The old brief, the new brief and a control with no brief run several times each, in parallel, on the same frozen input files; a script scores every output and prints a verdict, with no model grading. Use when the user wants to know if a prompt or brief change works (skill testi, brief karşılaştır, prompt A/B, bu değişiklik işe yarıyor mu), or types /vafer:eval.
compatibility: Claude Code with the Workflow tool and a shell with Python 3.
metadata:
  suite: vafer
  module: eval
  version: 0.1.0
---

# VAFER Eval

One workflow run gives every cell (one arm's brief on a copy of the fixture) its own agent. `scripts/vafer_eval.py score` then counts what the cells wrote and applies fixed rules. No agent judges quality.

Use it for one stage whose output a script can measure: a judge's scores, a section's length, repeated text. Not for whole-skill runs (agents cannot start workflows), quality a model would grade, web-backed stages unless `web` is true, or pulling briefs out of a workflow script; copy the brief into a file by hand.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. Write a spec after `examples/judge-ties/spec.json`: `fixture` (the frozen input folder), `task` (the line every cell gets, `{RUN}` marks its folder), 2 to 4 `arms` with `brief`, `effort` and an optional `model` (the arm without `brief` is the control), `reps` 3 to 8, `outputs`, `metrics` (kinds `words`, `count`, `repeats`, `json`, `exists`, `minutes`, `cmd`; role `target` or `guard`), `compare: [old, new]`. The script's docstring lists every field.
3. Prep a new run folder `<project>/.vafer/bench/<YYYY-MM-DD>-<ascii-slug>/`: `python "<this skill's folder>/scripts/vafer_eval.py" prep "<spec>" "<run>"`. Fix every entry in `errors` and prep again. It copies the fixture into the cells, writes `cells.json` (which arm each cell holds), `mark.py` and a `TASK.md` per cell. Do not show `cells.json` to any agent.
4. Tell the user in one line: cells, `est_agents` agents, the effort and about `est_minutes` minutes, for example `15 hücre · 15 ajan · low · ~4 dk`. A failed cell adds one retry.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/eval.js",
  args: { ...<prep's args>, script: "<this skill's folder>/scripts/vafer_eval.py" }
})
```

`args` is the object prep printed, `{run, python, web, cells: [{id, effort, model}]}`, passed as an object. The call returns at once with a run id; the result arrives later as a task notification.

All cells run in one parallel wave. Each agent runs `mark.py <cell> start`, follows its `TASK.md` inside the cell folder and runs `mark.py <cell> end`. A cell that failed or wrote nothing runs once more from a clean copy; a second failure puts it in `lost`.

## Score

Run the `score` command from the result: `python "<script>" score "<run>"`. A cell is valid when it has an end mark and every output. The verdict, for the two compared arms:

- `TOO FEW`: old or new has fewer than 3 valid cells.
- `NOTHING TO FIX`: the control meets every target's `pass` in at least 80% of its cells.
- `ADOPT`: a target is better in new with p ≤ 0.05 (exact permutation test), no target is worse, no guard broken.
- `KEEP OLD`: everything else.

It writes `<run>/scores.json` and `<run>/eval.md`.

## Deliver

Reply in the user's language with the `line` as printed, the verdict and every entry of `flags` (high spread, a changed fixture, lost cells). On `ADOPT`, offer to put the new brief in place; change nothing without the user's answer. When `ok` is false, say what failed in one line.
