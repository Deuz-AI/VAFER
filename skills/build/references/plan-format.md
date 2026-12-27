# Plan format

Run `scripts/vafer_build.py lint <plan.md>` before building.

## Header

Before the first task:

- `Goal:` one sentence on what the build delivers.
- `Suite:` the command that runs the whole test suite. `package` runs it on the finished branch.
- `Spec:` existing spec path relative to plan, then repo. Optional for old plans. Use one line per criterion, e.g. `- AC1: Empty input returns []`.

## Task block

Each task starts with `## T<n>: <title>`, which becomes the commit message. Field lines follow, with `Do:` last:

- `Files:` every file the task creates, edits or deletes, comma-separated, relative to the repo root. No wildcards, folders, absolute paths or `..`. Other edits stop the gate.
- `Needs:` earlier task ids this task builds on, or `none`.
- `Consumes:` names (functions, files, settings) this task uses from a task in its Needs chain. Optional.
- `Produces:` names later tasks may consume. Separate signatures at top level with commas or semicolons.
- `Covers:` criterion IDs, e.g. `AC1, AC2`. Each spec ID needs at least one task. Omit for unnumbered specs.
- `Run:` one test command for this task. Use a targeted test from the repo root, portable between cmd.exe and sh.
- `Proof:` only `exempt: <reason>`, for a refactor or docs edit. Otherwise the gate reruns `Run:` without the change and refuses a pass. The reviewer sees the reason.
- `Risk:` `normal` (default) or `high` for an independent task review.
- `Effort:` `low`, `medium` (default) or `high`, the implementer's reasoning effort.
- `Do:` what to build, to the end of the block; may span lines.

## Rules lint checks

Unique ids; Files, Run and Do present; code fences closed; Needs name only earlier tasks; every Consumes is produced by a task in the Needs chain; no TBD, TODO or "as appropriate"; at most 12 tasks.

Waves identify dependencies. One task writes at once. Declare shared state in Needs.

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
