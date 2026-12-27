---
name: build
description: Execute an approved VAFER coding plan with per-task tests and local Git commits (onaylı planı uygula). Run serially in Codex.
---

# VAFER Build for Codex

Codex builds a plan of any size in the session, one task at a time. The user gets a branch with one tested commit per task and `card.md`, the evidence for each requirement. It takes one reviewer, plus one for each high-risk task, whatever `mode` and `est_agents` say. `est_minutes` applies. Leave the Workflow launch out and do not run the workflow JavaScript in Node.

Work in the current checkout, as [Where VAFER works](../../../skills/build/references/workspace.md) describes. Introduce the goal and each task in the user's language, e.g. `Plandan Teslime · CSV dışa aktarımı` and `T1 · Başlık satırını doğrula`.

1. For an undecided or unapproved multi-step change use [$vafer:plan](../plan/SKILL.md). For an approved plan, inspect the test commands and explain that Build makes local commits. Preserve unrelated work and respect permissions. On a dirty tree stop before editing, report the obstruction and leave existing changes alone.
2. Use the absolute [Build script](../../../skills/build/scripts/vafer_build.py) with Python for every command. Run `lint "<run>/plan.md"`, then `start "<run>" "<run>/plan.md" "<repo>"`. A refused command stops the run. If it is already verified, refresh the status and finish.
3. Follow [In this session](../../../skills/build/SKILL.md#in-this-session) from there. For each step `brief` prints what to do, with the files, the test and the gate command. The gate owns commits.
4. The two kinds of review need a fresh subagent. If none is available or authorized, review the branch yourself and disclose the same-session review. After a high-risk task the build then stops and stays INCOMPLETE, because its evidence has to be independent. [$vafer:review](../review/SKILL.md) explains the evidence, and [$vafer:debug](../debug/SKILL.md) the way to work in a second attempt. A high-risk task that its review rejects is built and reviewed again, once. After a second rejection stop and show both reviews. The correction after the review of the branch has two attempts, like a task.
5. Use [$vafer:verify](../verify/SKILL.md) on this run, which means `status "<run>"`, also for partial runs. Show the user `<run>/card.md` with the evidence per requirement, translated if they want. It is also the text to paste into a pull request. Report issues and make no delivery claim without PASS. Close with [$vafer:finish](../finish/SKILL.md), which shows what is left and offers a merge, a pull request or keeping the branch. Do not push or merge unless requested.
