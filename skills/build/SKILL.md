---
name: build
description: Use when an approved coding plan is ready to implement and test (planı uygula, kodla). For a new plan use vafer:plan.
compatibility: Claude Code with the Workflow tool, git, and a shell with Python 3. The project must be a git repository.
metadata:
  suite: vafer
  module: build
  version: 0.3.0
---

# VAFER Build

Follow vafer:workspace. Work in place with one writer. Announce a short goal in the user's language.

## Before launching

1. Without the `Workflow` tool, say so in one line and stop.
2. The plan follows `references/plan-format.md`. With no plan, or one in another format, write it with `vafer:plan` first.
3. Save the plan as `plan.md` in the run folder `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/`, which the script keeps out of git.
4. Lint it: `python "<this skill's folder>/scripts/vafer_build.py" lint "<run>/plan.md"`. Resolve flags before starting. Reconfirm material changes to an approved plan.
5. The working tree must be clean apart from the run folder; ask the user to commit or stash changes. `.gitignore` should cover build output such as `__pycache__`; stray files block a resume.
6. Show tasks, `est_agents` and `est_minutes` once. Each failed first attempt adds one agent. Approval of the presented plan includes launch and cost. Launch at once after `/vafer:build` or a request this size; otherwise wait for a yes. Planning alone grants no permission to execute.

## Launch

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/build.js",
  args: {
    title: "<short goal>", language: "<user language, e.g. Turkish>",
    plan: "<run>/plan.md",
    repo: "<repo root>",
    run: "<run>",
    script: "<this skill's folder>/scripts/vafer_build.py",
    python: "python",
    review: true
  }
})
```

Write every path absolute, with forward slashes; pass `args` as an object. On Windows use `py -3` when `python` is missing. `review: false` skips the reviewer; `limits: {tasks}` shrinks a smoke-test run.

The call returns at once with a run id; note it. The result arrives later as a task notification; leave the repository alone until then.

## What the workflow does

1. **Start.** Check plan and spec fingerprints, clean tree and branch. On main/master create `vafer-build/<run name>`.
2. **Build.** One task at a time. Write the failing test first, then change only declared files.
3. **Gate.** The implementer runs it once: test the task, rerun its test without the change and commit. A test that still passes is refused. New Python functions are emptied when the first rerun shows too little. Other edits block the test. For `Risk: high`, require vafer:review before the next writer.
4. **Fix.** Give each failed task one `vafer:debug` attempt. Park second failures and skip dependent or overlapping tasks.
5. **Review.** The reviewer calls `package`, checks the diff against the spec, writes `review.json` for the returned HEAD with criterion evidence, reads the test of each weak task into `proof`, judges exemptions and runs `status`. Skipping review is for smoke tests only.

## Deliver

Run `python "<script>" status "<run>"` when the workflow returns, even after a partial result if start succeeded. This invokes the shared `vafer:verify` checks. Read JSON on exit 1 too. The workflow's `workflow_ok` describes execution. Only a fresh `PASS` in `verify.json` with no workflow failure permits delivery.

Show the user `<run>/card.md`, the evidence per requirement, translated if they want. It is also the text to paste into a pull request. Add rulings, parked or skipped tasks, and stray files in the user's language. For FAIL or INCOMPLETE, explain the next required check. Use vafer:finish for the inventory. Only on PASS offer PR, merge or keep. Do not push or merge without permission.

## Resume

Use `resumeFromRunId` next to `scriptPath` for a cut-off workflow with unchanged inputs. Without the id, repeat the launch. Start skips passed tasks still in history, preserves the one-fix limit and repeats missing final verification. Start accepts uncommitted edits when all belong to the next task. Tell the user about them before the relaunch; leave them alone. Changed inputs, parked work requiring another attempt or a pre-0.8 ledger need a fresh run folder and reconciled plan.
