---
name: verify
description: Verify edits or delivery evidence (değişiklikleri doğrula, testleri çalıştır, teslime hazır mı). Report targeted, full or VAFER Build scope.
---

# VAFER Verify for Codex

Follow [VAFER Verify](../../../skills/verify/SKILL.md). Resolve its script paths from the source skill. From the VAFER root:

- For a recorded build, run `python skills/build/scripts/vafer_build.py status "<run>"`. Recompute it even if an older report says PASS.
- Otherwise select the relevant trusted test command and run `python skills/verify/scripts/vafer_verify.py . "<output>" --scope targeted --command "<command>"`. Use separate outputs for targeted and full checks. Omit the command if no tests apply.

Give the scope, verdict, reasons and evidence path. A targeted check cannot certify a Build. Route requested fixes to [$vafer:debug](../debug/SKILL.md).
