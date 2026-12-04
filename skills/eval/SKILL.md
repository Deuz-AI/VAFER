---
name: eval
description: Tests whether a change to one stage brief helps. The old brief, the new brief and an optional control run several times each, in parallel, on the same frozen input files; a script scores every output, blind judges compare old and new in both orders where no count can, and the script prints a verdict. Use when the user asks if a prompt or brief change works (skill testi, brief karşılaştır, prompt A/B), or types /vafer:eval.
compatibility: Claude Code with the Workflow tool and a shell with Python 3.
metadata:
  suite: vafer
  module: eval
  version: 0.2.0
---

# VAFER Eval

One workflow run gives every cell (one arm's brief on a copy of the fixture) its own agent; `scripts/vafer_eval.py score` applies fixed rules to what they wrote. Use it for one stage whose output a script can measure or a reader can compare. Not for whole-skill runs (agents cannot start workflows), web-backed stages unless `web` is true, or pulling briefs out of a workflow script; copy the brief into a file by hand. A `judge` metric compares two arms blind and in both orders; it gives no absolute quality score.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. Write a spec after `examples/judge-ties/spec.json` (script metrics) or `examples/editor-readability/spec.json` (a judge metric and a facts guard): `fixture`, `task` (`{RUN}` marks the cell folder), 2 to 4 `arms` with `brief`, `effort`, `model` (no `brief` makes the control), `reps` 3 to 8, `outputs`, `metrics` (kinds `words`, `count`, `repeats`, `json`, `exists`, `minutes`, `cmd`, `judge`; role `target` or `guard`), `compare: [old, new]`. The script's docstring lists every field.
3. Prep a new run folder `<project>/.vafer/bench/<YYYY-MM-DD>-<ascii-slug>/`: `python "<this skill's folder>/scripts/vafer_eval.py" prep "<spec>" "<run>"`. Fix every `errors` entry and prep again; pass on `warnings`. Show no agent `cells.json` or `judges.json`.
4. Tell the user in one line: cells, judge folders, `est_agents` agents, the efforts, about `est_minutes` minutes and `est_tokens` tokens, for example `10 hücre + 10 jüri · 21 ajan · low/medium · ~13 dk · ~1,6 M token`. The token figure is rough, from one measured run.

## The judge metric

Use `{name, kind: "judge", role, file, question, effort}` when no count answers "does it read better?". The ` pairs ` step pairs the valid cells of old and new by rep and gives each pair two judge folders, one per order, with the texts as `A.md` and `B.md`. A pair is a win only when both orders prefer the same arm; when they disagree the judge followed the position and the pair is `inconsistent`. A sign test over the wins gives p; under 5 reps never reach p ≤ 0.05. A flag such as `judges favoured the second text in 8 of 10 verdicts` means position bias.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/eval.js",
  args: { ...<prep's args>, script: "<this skill's folder>/scripts/vafer_eval.py" }
})
```

`args` is the object prep printed, passed as an object. The result arrives later as a task notification.

All cells run in one parallel wave. Each agent runs `mark.py <cell> start`, which prints its task, does it and runs `mark.py <cell> end`. A failed cell runs once more from a clean copy, then goes in `lost`. When `judge` is true, a runner does the pairs step, then every judge folder gets an agent; the result adds `judges` and `lost_judges`.

## Score

Run the `score` command from the result: `python "<script>" score "<run>"`. A cell is valid with an end mark and every output. The verdict:

- `TOO FEW`: old or new has fewer than 3 valid cells.
- `NOTHING TO FIX`: the control meets every target's `pass` in at least 80% of its cells (judge metrics aside).
- `ADOPT`: a target is better in new with p ≤ 0.05, no target is worse, no guard broken.
- `KEEP OLD`: everything else.

It writes `<run>/scores.json` and `<run>/eval.md`; a judge metric reads `readability 5–0 (1 inconsistent, p 0.031)`.

## Deliver

Reply in the user's language with the `line` as printed and every entry of `flags`. On `ADOPT`, offer to put the new brief in place; change nothing without the user's answer. When `ok` is false, say what failed in one line.
