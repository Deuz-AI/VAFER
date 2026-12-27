---
name: debug
description: Use when a test fails, an error needs a root cause or the user wants a bug fixed (hata ayıkla, neden bozuldu, hatayı düzelt). For checking a finished change use vafer:verify.
compatibility: A session with project files and a shell for reproducing the issue. No workflow required.
metadata:
  suite: vafer
  module: debug
  version: 0.2.0
---

# VAFER Debug

Work in the current session. Work in the current checkout, as `../build/references/workspace.md` describes. For a session timeline or folder origin use vafer:finish. For diagnosis only, leave code, tests and configuration unchanged. A request to explain a failure is diagnosis only. Respect any restrictions on reproducing it.

## Investigate

1. Read the failing command, exact error, relevant code and recent changes. Record expected and actual behavior and the smallest reproducer. Reduce inputs without touching user data. Use disposable fixtures for stateful reproductions.
2. Reproduce on the current revision. If it cannot be reproduced, report what was tried, remaining uncertainty and the smallest missing input. Do not guess a fix.
3. Trace the bad value or transition to its first divergence. Compare a working case. Form one falsifiable hypothesis, predict a result and run the narrowest distinguishing check. Record the evidence before changing hypotheses.
4. After three failed hypotheses, stop trying patches. Reassess architecture, assumptions and environment boundaries. Report remaining unknowns and the next discriminating observation.

## Act on the request

- Diagnosis only: return cause, evidence and suggested correction. Stop here.
- A requested small, local fix: first write a regression test and see the expected failure. Apply the smallest correction, rerun the reproducer, then use `vafer:verify` on the affected scope. Report remaining failures and coverage.
- For multiple dependent changes, pass the reproducer, evidence, constraints and regression expectations to `vafer:plan`. Wait for the single plan approval before coding.
- Within `vafer:build`, a failed task gets one attempt more, in its declared files. The brief of the task gives the reason, the log and the place for notes. Report blocked on a wider change or insufficient evidence. The gate owns the retry result. Do not invoke another workflow.

## Report

Use the user's language. Include the failing command, root cause or uncertainty, evidence, regression result and remaining risk. Save fix notes in `.vafer/build/<YYYY-MM-DD>-<ascii-slug>/debug.md`. Inside Build, use the file that the brief names. Keep secrets out of notes.
