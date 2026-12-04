---
name: eval
description: Tests whether a change to one stage brief helps. The old brief, the new brief and an optional control run several times each, in parallel, on the same frozen input files; a script scores every output, blind judges compare old and new in both orders where no count can, and the script prints a verdict. Use when the user asks if a prompt or brief change works (skill testi, brief karşılaştır, prompt A/B), or types /vafer:eval.
compatibility: Claude Code with the Workflow tool and a shell with Python 3.
metadata:
  suite: vafer
  module: eval
  version: 0.3.0
---

# VAFER Eval

One workflow run gives every cell (one arm's brief on a copy of the fixture) its own agent; `scripts/vafer_eval.py score` applies fixed rules to what they wrote. Use it for one stage whose output a script can measure or a reader can compare. Not for whole-skill runs (agents cannot start workflows), web-backed stages unless `web` is true, or pulling briefs out of a workflow script; copy the brief by hand.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. Write a spec after `examples/judge-ties/spec.json` (script metrics) or `examples/editor-readability/spec.json` (a judge metric and a facts guard): `fixture`, `task` (with `{RUN}`), 2 to 4 `arms` with `brief`, `effort`, `model` (no `brief` makes the control), `reps` 3 to 8, `outputs`, `metrics` (kinds `words`, `count`, `repeats`, `json`, `exists`, `minutes`, `cmd`, `judge`; role `target` or `guard`), `compare: [old, new]`. The script's docstring lists every field. In briefs and the task, prep replaces `{RUN}` (the cell folder), `{PYTHON}` (the interpreter) and `{SPEC}` (the spec's folder).
3. Prep a new folder `<project>/.vafer/bench/<YYYY-MM-DD>-<ascii-slug>/`: `python "<this skill's folder>/scripts/vafer_eval.py" prep "<spec>" "<run>"`. Fix every `errors` entry and prep again; pass on `warnings`. Show no agent `cells.json` or `judges.json`.
4. Tell the user: cells, judge folders, `est_agents` agents, the efforts, about `est_minutes` minutes and `est_tokens` tokens, for example `16 hücre + 16 jüri · 33 ajan · low/medium · ~3 dk · ~2 M token`.

## The judge metric

Use `{name, kind: "judge", role, file, question, effort}` when no count answers "does it read better?"; it gives no absolute score. The ` pairs ` step pairs the valid cells of old and new by rep and gives each pair two judge folders, one per order, texts as `A.md` and `B.md`. A pair is a win only when both orders prefer the same arm; when they disagree the pair is `inconsistent`. A sign test over the wins gives p; use 8 reps for a judge metric. A flag `judges favoured the second text in 8 of 10 verdicts` means position bias.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/eval.js",
  args: <the args object prep printed>
})
```

Pass it as an object; the result comes as a task notification.

All cells run in one parallel wave. Each agent runs `mark.py <cell> start`, which prints its task, does it and runs `mark.py <cell> end`. A failed cell runs once more from a clean copy, then goes in `lost`. When `judge` is true, a runner does the pairs step, then every judge folder gets an agent; the result adds `judges` and `lost_judges`.

## Score

Run the result's `score` command: `python "<script>" score "<run>"`. A cell is valid with an end mark and every output. The verdict:

- `TOO FEW`: old or new has fewer than 3 valid cells, or, with no guard broken, new won most pairs of a judge target and lost none, short of p ≤ 0.05.
- `NOTHING TO FIX`: the control meets every target's `pass` in at least 80% of its cells (judge metrics aside) and new beats the control on no script target at p ≤ 0.05.
- `ADOPT`: a target is better in new with p ≤ 0.05, no target is worse, no guard broken.
- `KEEP OLD`: everything else.

It writes `<run>/scores.json` and `<run>/eval.md`; a judge metric reads `readability 5–0 (1 inconsistent, p 0.031)`.

## Deliver

Reply in the user's language with the `line` as printed and every entry of `flags`. On `ADOPT`, offer to put the new brief in place; change nothing without the user's answer. When `ok` is false, say what failed in one line.
