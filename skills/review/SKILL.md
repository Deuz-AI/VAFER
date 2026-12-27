---
name: review
description: Use when reviewing a patch, checking a risky task or assessing code quality against requirements (kod incele, değişikliği değerlendir).
metadata:
  suite: vafer
  module: review
  version: 0.1.0
---

# VAFER Review a change

Read the actual diff, plan, spec and tests. Check regressions, edge cases, scope and whether the test would catch the requested failure. Rank findings by severity with file, line and evidence. Review only. Do not edit project code or commit.

For a Build task marked `Risk: high`, use a fresh independent reviewer. The implementer cannot attest independence. Without one, report INCOMPLETE. The reviewer gets the instructions from `python "<this skill's folder>/../build/scripts/vafer_build.py" brief "<run>" check --task T1`. They ask for the following. Read the passing SHA from ledger.jsonl, inspect that commit, the failing evidence in logs/T1-removed.log, written when the gate ran the test without the change, and the successful logs/T1.log. If logs/T1-emptied.log exists, the gate also ran the test with the new functions emptied. A run from 0.9 has logs/T1-red.log instead. An exempt task has no failing log: judge the reason in its ledger entry and give it as `red`. Replace T1 with the actual ID. Verify that the failure comes from the missing change. Write only `<run>/logs/T1-review.json` using the actual values.

```json
{"task":"T1","commit":"<full task SHA>","reviewer":"<reviewer identity>","independent":true,"met":true,"red":"<observed failure>","evidence":"<file, assertion and scope>"}
```

Use met false if the evidence is insufficient. Run Build status and check pending_reviews before proceeding. At the end inspect the whole branch separately. `python "<this skill's folder>/../build/scripts/vafer_build.py" brief "<run>" review` prints the steps and the format of review.json. `package` lists the tasks per proof result. Read the test of every task under `weak` and record it under `proof`, for example `"proof": {"T2": {"met": true, "evidence": "tests/test_x.py:14 compares the new header"}}`. Use met false if the test would pass without the change, or if the reason of an exempt task does not hold. Delivery waits until every weak task has an entry. Disclose same-session final reviews. No individual task review certifies the whole branch.
