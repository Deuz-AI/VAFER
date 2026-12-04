---
name: build
description: Carries out a written implementation plan as one Claude Code workflow. Independent tasks run in parallel waves. A script runs each task's test command and commits only on exit 0, records each result in a ledger that a rerun resumes from, and one reviewer checks the finished branch. Use when a plan is ready and the user asks to build, implement or execute it (planı uygula, kodla, yap), or types /vafer:build. Not for writing the plan itself.
compatibility: Claude Code with the Workflow tool, git, and a shell with Python 3. The project must be a git repository.
metadata:
  suite: vafer
  module: build
  version: 0.1.0
---

# VAFER Build

One workflow run carries out a plan. Implementers work on a wave's tasks in parallel; then `scripts/vafer_build.py gate` runs each task's test command and commits its files only on exit 0. No agent decides that a task is done: the script, the ledger and git do.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. The plan follows `references/plan-format.md`. With no plan yet, write one in that format first; this skill does not design.
3. Save the plan as `plan.md` in the run folder `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/`, which the script keeps out of git.
4. Lint it: `python "<this skill's folder>/scripts/vafer_build.py" lint "<run>/plan.md"`. Fix every entry in its JSON `flags` and lint again until none are left.
5. The working tree must be clean apart from the run folder; ask the user to commit or stash changes. `.gitignore` should cover build output such as `__pycache__`; stray files block a resume.
6. Tell the user in one line: tasks, waves, `est_agents` agents and about `est_minutes` minutes, for example `6 görev · 3 dalga · 11 ajan · ~20 dk`. Each failed task adds a fixer and its wave one re-gate.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/build.js",
  args: {
    plan: "<run>/plan.md",
    repo: "<repo root>",
    run: "<run>",
    script: "<this skill's folder>/scripts/vafer_build.py",
    python: "python",
    review: true
  }
})
```

Write every path absolute, with forward slashes; pass `args` as an object. On Windows use `py -3` when `python` is missing. `review: false` skips the reviewer; `limits: {wave_width, tasks}` shrinks a smoke-test run.

The call returns at once with a run id; note it. The result arrives later as a task notification; leave the repository alone until then.

## What the workflow does

1. **Start.** A runner calls `start`: it lints again, refuses a dirty tree, creates `vafer-build/<run name>` when HEAD is on main or master, and drops tasks the ledger shows as passed.
2. **Build.** One implementer per task of the wave, at the task's Effort. Each edits only its Files, runs its Run line and does not commit.
3. **Gate.** A runner calls `gate` for the wave. On exit 0 the script commits the task's declared files; changed files no task declared are reported as stray and left alone.
4. **Fix.** Each failed task gets one fixer at high effort, then one re-gate. A task that fails again is parked, and the tasks that need it or share a file with it are skipped.
5. **Review.** A reviewer calls `package` (the diff and the Suite line), then writes `review.json` with file:line findings. It fixes nothing.

## Deliver

When the result arrives, run its `status` command: `python "<script>" status "<run>"`. It rebuilds the counts from the ledger and git, drops review findings outside the diff and prints a `line`. Reply in the user's language with:

- that `line` as printed;
- the `rulings`, the `parked` and `skipped` tasks, and any `stray` files;
- each finding as `file:line severity claim`.

Then make one offer: open a pull request, merge the branch, or keep it. Nothing is pushed or merged without the user's answer. When `ok` is false, say what failed in one line.

## Resume

If the run was cut off, make the same call with `resumeFromRunId: "<run id>"` next to `scriptPath`; finished agents come from the cache. When the run id is lost, launch the same call again: `start` reads `<run>/ledger.jsonl` and skips every task whose pass commit is still in the branch. Uncommitted edits from a cut-off wave make `start` refuse; show `git status` and let the user stash or discard them.
