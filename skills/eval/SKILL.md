---
name: eval
description: Use when the user wants to know whether a change to a prompt, skill or stage brief really helps (skill testi, brief karşılaştır, prompt A/B). Old, new and a control run several times on frozen inputs; a script and blind judges give the verdict. Not for whole-skill runs.
compatibility: Claude Code with the Workflow tool and a shell with Python 3.
metadata:
  suite: vafer
  module: eval
  version: 0.3.2
---

# VAFER Eval

One workflow run gives every cell (one arm's brief on a copy of the fixture) its own agent; `scripts/vafer_eval.py score` applies fixed rules to what they wrote. Use it for one stage whose output a script can measure or a reader can compare. Not for whole-skill runs (agents cannot start workflows), web-backed stages unless `web` is true, or pulling briefs out of a workflow script; copy the brief by hand.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. Write a spec after `examples/judge-ties/spec.json` (script metrics) or `examples/editor-readability/spec.json` (a judge metric and a facts guard): `fixture`, `task` (with `{RUN}`), 2 to 4 `arms` with `brief`, `effort`, `model` (no `brief` makes the control), `reps` 3 to 8, `outputs`, `metrics` (kinds `words`, `count`, `repeats`, `json`, `exists`, `minutes`, `cmd`, `judge`; role `target` or `guard`), `compare: [old, new]`. The script's docstring lists every field. In briefs and the task, prep replaces `{RUN}` (the cell folder), `{PYTHON}` (the interpreter) and `{SPEC}` (the spec's folder).
3. Prep a new folder `<project>/.vafer/bench/<YYYY-MM-DD>-<ascii-slug>/`: `python "<this skill's folder>/scripts/vafer_eval.py" prep "<spec>" "<run>"`. Fix every `errors` entry and prep again; pass on `warnings`. Show no agent `cells.json` or `judges.json`. Follow the checkout rules in `../build/references/workspace.md`.
4. Tell the user in one line: cells, judge folders, `est_agents` agents, the efforts, about `est_minutes` minutes and `est_tokens` tokens, for example `16 hücre + 16 jüri · 33 ajan · low/medium · ~3 dk · ~2 M token`. Both figures are rough. Launch at once after `/vafer:eval` or a request this size; otherwise wait for a yes, since workflows need the user's say-so.

## The judge metric

Use `{name, kind: "judge", role, file, question, effort}` when no count answers "does it read better?". The ` pairs ` step pairs the valid cells of old and new by rep and gives each pair two judge folders, one per order, texts as `A.md` and `B.md`. A pair is a win only when both orders prefer the same arm; when they disagree the pair is `inconsistent`. A sign test over the wins gives p; use 8 reps. A flag `judges favoured the second text in 8 of 10 verdicts` means position bias.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/eval.js",
  args: <the args object prep printed, plus language set to the user language>
})
```

Pass it as an object; the result comes as a task notification.

Each agent runs `mark.py <cell> start`, which prints its task, does it and runs `mark.py <cell> end`. A failed cell runs once more from a clean copy, then goes in `lost`. When `judge` is true, a runner does the pairs step, then every judge folder gets an agent; the result adds `judges` and `lost_judges`.

## Score

Run the result's `score` command: `python "<script>" score "<run>"`. A cell is valid with an end mark and every output. The verdict:

- `TOO FEW`: old or new has fewer than 3 valid cells, or, with no guard broken, new won most pairs of a judge target and lost none, short of p ≤ 0.05.
- `NOTHING TO FIX`: the control meets every target's `pass` in at least 80% of its cells and new beats the control on no script target at p ≤ 0.05.
- `ADOPT`: a target is better in new with p ≤ 0.05, no target is worse, no guard broken.
- `KEEP OLD`: everything else.

It writes `<run>/scores.json` and `<run>/eval.md`.

## Deliver

Report `line` verbatim and all `flags` in the user's language. On `ADOPT`, offer to put the new brief in place; change nothing without the user's answer. Explain failures briefly.
