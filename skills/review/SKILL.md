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

For a Build task marked `Risk: high`, use a fresh independent reviewer. The implementer cannot attest independence. Without one, report INCOMPLETE. Read the passing SHA from ledger.jsonl, inspect that commit, the failing evidence in logs/T1-red.log and the successful logs/T1.log. Replace T1 with the actual ID. Verify the first failure was expected. Write only `<run>/logs/T1-review.json` using the actual values.

```json
{"task":"T1","commit":"<full task SHA>","reviewer":"<reviewer identity>","independent":true,"met":true,"red":"<observed failure>","evidence":"<file, assertion and scope>"}
```

Use met false if the evidence is insufficient. Run Build status and check pending_reviews before proceeding. At the end inspect the whole branch separately and follow the review.json contract. Disclose same-session final reviews. No individual task review certifies the whole branch.
