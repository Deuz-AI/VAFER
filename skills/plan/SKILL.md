---
name: plan
description: Use when a feature or change is decided and needs an implementation plan before any code (plan yaz, planla, uygulama planı). Writes a plan vafer:build can run, cut into small tasks with exact tests, and checks it by script. Not for deciding what to build, nor for carrying the plan out.
compatibility: Any host with file tools and a shell with Python 3, for the lint script that comes with vafer:build in the same plugin. A subagent tool is optional; it adds one fresh reader for larger plans.
metadata:
  suite: vafer
  module: plan
  version: 0.4.0
---

# VAFER Plan

Write a runnable plan in this session. Each implementer sees only the goal, spec and its task. Decide shared interfaces, exact values and test assertions now. Leave implementation bodies to the implementer.

## Before writing

- **Is it decided?** Send unresolved design choices to `vafer:design` and keep the user's original request. A small, clear edit needs no plan.
- **Inputs.** Read the provided spec, conversation, debug evidence or existing plan. Reuse Design's run and `spec.md`. Otherwise create a run-local spec covering requirements, compatibility and constraints. Preserve user files. Write each acceptance criterion on a line like `- AC1: Empty input returns []`. Use `Spec:` to name that file in the plan. Existing plans without identified criteria remain valid.
- **Read the code** the plan touches, its suite command and its conventions.
- **Ask** at most three questions, only ones whose answers change the plan; otherwise note the assumption in the spec.

## Cut the tasks

Work in the current checkout, as `../build/references/workspace.md` describes. Map file ownership. The format allows 12 tasks. Build makes them one at a time, in plan order. Use action-oriented task titles in the user's language.

Each block follows `../build/references/plan-format.md`:

- `Files:` every file the task touches, its test included; the gate commits nothing else.
- `Needs:` only tasks whose output it uses; each extra one can skip this task when that one fails.
- `Produces` and `Consumes`: the exact signature and its file, worded alike in both tasks. An implementer sees only its own block.
- `Covers:` IDs such as AC1, AC2. Assign each criterion to at least one task and give it a concrete assertion.
- `Run:` the narrowest command that runs this task's test and fails without the work; keep the full suite in the header. For a refactor or docs edit that no test can notice, add `Proof: exempt: <reason>`; the reviewer sees the reason.
- `Do:` the test first, its assertions holding the spec's exact values; then the signature, a line on the approach where a real choice is left, and a body only for an algorithm or copy the test does not fix.
- `Effort: high` for complex work. Independently mark critical changes (data loss, auth, payments or shared state) `Risk: high` to require vafer:review.

Then list the failure modes the spec implies but no test covers (empty input, a missing file, non-ASCII text, the largest value) and give each an assertion in the task that owns the code. `references/example.md` shows a good task beside a weak one.

## Check

Save the plan beside the spec as `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/plan.md`, the run folder build uses, and lint it until `flags` is empty:

`python "<this skill's folder>/../build/scripts/vafer_build.py" lint "<run>/plan.md"`

Read it against the spec: every requirement has a task, every name is spelled one way, no Do line decides nothing ("handle errors", "add tests"), and the plan is shorter than the code it describes.

For four or more tasks, give one subagent (the Agent tool, not a workflow) only the plan and spec paths, and ask for: spec requirements no task covers; tasks that cannot be built from their own block; `Run:` commands that would pass without the work; names that differ between tasks. It sees what the author fills in from memory. Fix what it reports and lint again. Smaller plans, or a host without subagents, rely on your reading.

## Hand off

Give the plan's path and one line from lint's output: tasks, `est_agents` agents and about `est_minutes` minutes, for example `6 görev · 8 ajan · ~28 dk`. With `mode` `session`, up to three tasks, say `3 görev · bu oturumda, 1 inceleyici ajan · ~19 dk`. For planning alone, stop without coding. For implementation, show assumptions and ask once. Ask the user to read the plan and approve building it. Only after a yes, start `vafer:build` on that folder. Explicit approval of this plan already counts.
