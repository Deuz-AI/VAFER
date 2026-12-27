---
name: verify
description: Use when asked to verify changes, run relevant tests or check if a build is ready (değişiklikleri doğrula, testleri çalıştır, teslime hazır mı). For investigating a failure use vafer:debug.
compatibility: Python 3 and a shell with project test tools. Build verification also uses git and the bundled build script. No workflow required.
metadata:
  suite: vafer
  module: verify
  version: 0.2.0
---

# VAFER Verify

Work in the current checkout, as `../build/references/workspace.md` describes. A check of other changes writes nothing into the project. A run that executed no test, because none was found, none matched or all were skipped, cannot pass. Report what the evidence establishes. Never edit source or tests while verifying. Only execute trusted commands appropriate for the request.

## A VAFER Build

Use the specified run or the Build result's run folder. Check it against the current repository. Run:

`python "<this skill's folder>/../build/scripts/vafer_build.py" status "<run>"`

This recomputes the decision from the plan, spec, ledger, git, suite and review. Read the returned JSON even on exit 1. For a missing review or a stale suite, a fresh reader follows what `python "<this skill's folder>/../build/scripts/vafer_build.py" brief "<run>" review` prints. Do not replace missing evidence with a standalone test result. Only PASS permits delivery. Report the line, reasons, unverified criteria and any findings. The report is `<run>/verify.json`. Show the user `<run>/card.md`, the summary with one row per requirement, translated if they want. It is also the text to paste into a pull request.

## Other changes

No VAFER history is required. Identify the affected files using the request, local edits and relevant diffs, including untracked files. With no git use the given paths. Read project instructions, test configuration and nearby tests. Choose the smallest existing test command exercising the change. Prefer the project's own runner. When asked for project-wide checks, also run the full suite, even if targeted tests failed. Do not install dependencies or change the project to make a test pass.

When the user names a command, run exactly that one. From the project root:

`python "<this skill's folder>/scripts/vafer_verify.py" . --scope targeted --command "python -m unittest tests.test_profile"`

A folder such as `.vafer/build/<date>-<name>-verify/targeted` after the dot keeps log and report when the user wants a record. Give each scope its own.

Replace the example with the selected shell command, quoting it for the host. Use `--scope full` for the project suite. If no applicable test exists, omit `--command` to report INCOMPLETE. Missing tools cannot establish a pass. Read `tail`, the end of the output, or the log for skips and false successes the script does not know.

## Report

Give the user the scope, actual commands, result, the lines of the output that show it and any unchecked behavior. Include counts only if the runner provides them. A targeted PASS covers only those tests. A failure takes precedence over missing evidence. Do not claim completion on FAIL or INCOMPLETE. For a requested fix, hand the failure to `vafer:debug`.
