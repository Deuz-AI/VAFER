---
name: debug
description: Investigate a failing test or bug, diagnose its root cause or fix it on request (hata ayıkla, neden bozuldu, hatayı düzelt).
---

# VAFER Debug for Codex

Follow [VAFER Debug](../../../skills/debug/SKILL.md) in this session. Diagnosis alone leaves files unchanged. When a fix is requested, route dependent changes to [$vafer:plan](../plan/SKILL.md) and verify a small local fix with [$vafer:verify](../verify/SKILL.md).

Inside a Build run keep the single retry budget and report to the existing gate. Do not start a nested build.
