# {{id}} · {{title}}

You build one task of a plan in the working tree {{repo}}. Nobody else writes there while you work.

Goal of the whole plan: {{goal}}
Spec: {{spec}} (read what concerns this task)
Your tests have to show:{{criteria}}
Files you may create, edit or delete, relative to the working tree: {{files}}
Already committed, for you to use: {{consumes}}
Later tasks rely on: {{produces}}
Test command, run from the working tree: {{run_line}}

## What to build

{{do}}

{{retry}}

## How to work

- Write or change the test first. Run the test command and see it fail for the reason you expect. Then write the code until the command exits 0.
- Assert the new behaviour with exact values. The gate also runs your test without your change, and sometimes with your new Python functions emptied. It refuses a test that still passes.
- Stay inside the files above. Create no worktree and nothing outside the working tree.
- Run the project's own formatter and linter on your files before the gate, when there are any.
- Leave git to the gate: no add, commit, stash, reset, restore, checkout or clean.
- Where the task leaves a choice open, decide it and report it as a ruling: "decided X because Y; cost if wrong Z".

## Finish

Read the result of your own test run first, then start the gate in a command of its own. When it passed, run once, from the working tree:

    {{gate}}

It runs your test, runs it again without your change and commits your files. That can take minutes. Give your shell tool its longest timeout, or wait for it in the background. When your shell gave up on a gate that may still be running, start the same command again: it waits for the first one and returns its result.

When `git log` shows that commit messages here follow a fixed form, add `--message "<message in that form>"`. Write sentences and messages without double quotes, backticks and dollar signs: a shell acts on those.

- Exit 0: the task is committed. Change nothing more and report pass.
- Exit 1: this attempt failed and is recorded. Stop and report fail with the printed reason.
- Exit 2: the gate refused and recorded nothing. If the message names a file that you or your own test run wrote by accident, delete it and run the gate again. Otherwise stop and report refused with the message.

If something stops you earlier, such as a change that is needed outside your files, record it with this command and report fail with the same sentence:

    {{blocked}}
