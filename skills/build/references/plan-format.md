# Plan format

`scripts/vafer_build.py lint <plan.md>` reads this format. Keep the plan in the run folder or commit it; `start` refuses a working tree with uncommitted changes.

## Header

Before the first task:

- `Goal:` one sentence on what the build delivers.
- `Suite:` the command that runs the whole test suite. `package` runs it on the finished branch.
- `Spec:` optional path to a design or spec file.

## Task block

Each task starts with `## T<n>: <title>`. The title becomes the commit message `T<n>: <title>`. Field lines follow, with `Do:` last:

- `Files:` every file the task creates, edits or deletes, comma-separated, relative to the repo root. No wildcards, folders, absolute paths or `..`. The gate commits only these files; any other changed file is reported as stray and left uncommitted.
- `Needs:` earlier task ids this task builds on, or `none`.
- `Consumes:` names (functions, files, settings) this task uses from a task in its Needs chain. Optional.
- `Produces:` names later tasks may consume. Optional.
- `Run:` one test command for this task. Exit 0 with a changed file from Files means done. It runs from the repo root through the system shell (cmd.exe on Windows, sh elsewhere), so use a form that works in both, such as `python -m unittest tests.test_x`.
- `Effort:` `low`, `medium` (default) or `high`, the implementer's reasoning effort.
- `Do:` what to build. It runs to the end of the block and may span several lines.

## Rules lint checks

Unique ids; Files, Run and Do present; code fences closed; Needs name only earlier tasks; every Consumes is produced by a task in the Needs chain; no TBD, TODO or "as appropriate"; at most 12 tasks.

Tasks with no Needs between them and no shared file run in the same wave, at most 6 per wave. Tasks that touch shared build state should list each other in Needs.

## Example

```markdown
# Plan: greeting
Goal: Add a greet() helper and use it in the CLI.
Suite: python -m unittest discover -s tests

## T1: Add greet helper
Files: src/greet.py, tests/test_greet.py
Needs: none
Produces: greet
Run: python -m unittest tests.test_greet
Do: Write greet(name) that returns "Hello, <name>". Test it first.

## T2: Print the greeting
Files: src/cli.py, tests/test_cli.py
Needs: T1
Consumes: greet
Run: python -m unittest tests.test_cli
Effort: high
Do: Make the CLI print greet(user). Add a test for it.
```
