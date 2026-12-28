---
name: plan
description: Plan a decided change before coding (uygulama planı hazırla, görevlere böl, kod yazma). Check files, dependencies, acceptance coverage and tests.
---

# VAFER Plan for Codex

Follow [VAFER Plan](../../../skills/plan/SKILL.md) and [plan format](../../../skills/build/references/plan-format.md). If product behavior is unresolved use [$vafer:design](../design/SKILL.md). Resolve the source skill's relative links from its own folder.

From the VAFER root run `python skills/build/scripts/vafer_build.py lint "<run>/plan.md"` to check the plan. For large plans use a fresh reader when available and authorized, otherwise check the four questions yourself. Report the task order and `est_minutes`. Codex builds a plan of any size in the session with one reviewer, plus one for each high-risk task, so give that number in place of `est_agents`.

For plan-only requests, stop. For implementation, present the plan for a single approval, then use [$vafer:build](../build/SKILL.md). An already approved plan needs no repeat approval.
