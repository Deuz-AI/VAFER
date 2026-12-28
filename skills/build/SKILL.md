---
name: build
description: Use when an approved coding plan is ready to implement and test (planı uygula, kodla). For a new plan use vafer:plan.
compatibility: A git repository, git and a shell with Python 3. Plans of four or more tasks also use the Workflow tool where the host has it. A subagent tool gives the review to a fresh reader.
metadata:
  suite: vafer
  module: build
  version: 0.4.0
---

# VAFER Build

The user gets a branch with one tested commit per task and `card.md`, the evidence for each requirement. A script tests each task with and without its change and commits it. Never amend these commits: the evidence names them. Work in the current checkout, as `references/workspace.md` describes. Announce the goal in the user's language.

## Before building

1. The plan follows `references/plan-format.md`. Without one, use `vafer:plan` first.
2. Save it as `plan.md` in the run folder `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/`, which the script keeps out of git.
3. Lint it: `python "<this skill's folder>/scripts/vafer_build.py" lint "<run>/plan.md"`. Resolve flags and reconfirm material changes. The commands below belong to this script. Use absolute paths with forward slashes, and `py -3` when `python` is missing.
4. On a dirty tree, ask the user to commit or stash.
5. Show the tasks, `est_agents`, `est_minutes` and `mode` once. A workflow adds one agent per second attempt, two per rejected high-risk task and up to three for findings to fix; a session only the new reviewers. Approval of the presented plan includes launch and cost. Launch at once after `/vafer:build` or a request this size; otherwise wait for a yes.

`mode` is `session` for up to three tasks and `workflow` for more. Without the `Workflow` tool, build a plan of any size in this session, with one reviewer plus one per high-risk task.

## In this session

1. `start "<run>" "<run>/plan.md" "<repo>"`, with `--python "py -3"` if you use that. Each line your instructions want at the end of commits, such as Co-Authored-By, goes there as `--trailer "<line>"`. Exit 2 means stop and report. Tasks in `pending_reviews` get step 3 first.
2. For each printed task, in order, follow `brief "<run>" implement --task T1` yourself, gate included. After exit 1 follow it again as the second attempt. A second failure parks the task. Skip tasks that need it or its files.
3. After each high-risk task, one fresh subagent follows `brief "<run>" check --task T1`. When it reports met false, follow `brief "<run>" implement --task T1` again, which names what is missing, and ask a new subagent for the check. After a second met false stop and show both reviews.
4. After the last task, one fresh subagent follows `brief "<run>" review`.
5. If `to_fix` is above 0, follow `brief "<run>" fix` yourself. The correction has two attempts, and the brief says how to give it up. After exit 0 a new subagent follows the review brief.
6. Finish with `status "<run>"`.

Give a subagent the full command and have it follow the printed brief, with `effort: "high"` where possible. Without a subagent tool, review the branch yourself and say that the session reviewed its own work. The build then stops after a high-risk task.

## As a workflow

One agent per task follows the same brief, in order. Fresh agents make second attempts, review and fix.

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/build.js",
  args: {
    title: "<short goal>", language: "<user language>",
    plan: "<run>/plan.md", repo: "<repo root>", run: "<run>",
    script: "<this skill's folder>/scripts/vafer_build.py",
    python: "python",
    trailer: ["<line>"] // the --trailer lines of session step 1, if any
  }
})
```

Pass `args` as an object and note the run id. Leave the repository alone until the result arrives.

## Deliver

Run `status "<run>"`, the `vafer:verify` checks, also after a partial result. Read the JSON on exit 1 too. Only a fresh `PASS` permits delivery; otherwise name the next check.

Show `<run>/card.md`, translated if wanted, also as pull request text. Add rulings, parked tasks and stray files. Close with vafer:finish. Never push or merge without permission.

## Resume

Pass `resumeFromRunId` next to `scriptPath` with unchanged inputs. Without the id, or in a session, begin again with the same run folder. `start` skips finished tasks and accepts unfinished edits of the next one. Tell the user about them and leave them alone. For an unfinished correction it names the brief that continues it. Changed inputs or retrying parked work need a new run folder.
