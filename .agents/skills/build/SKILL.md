---
name: build
description: Execute an approved VAFER coding plan with per-task tests and local Git commits (onaylı planı uygula). Run serially in Codex.
---

# VAFER Build for Codex

Use the same Python gates as [VAFER Build](../../../skills/build/SKILL.md). Replace Claude's Workflow launch with the following local sequence. Do not run the workflow JavaScript in Node.

Start with [$vafer:workspace](../workspace/SKILL.md). Introduce the goal and each task in the user's language, e.g. `Plandan Teslime · CSV dışa aktarımı` and `T1 · Başlık satırını doğrula`.

1. For an undecided or unapproved multi-step change use [$vafer:plan](../plan/SKILL.md). For an approved plan, inspect the test commands. Explain that Build makes local commits. Preserve unrelated work and respect permissions. On a dirty tree stop before editing, report the obstruction and leave existing changes alone.
2. Use the absolute [Build script](../../../skills/build/scripts/vafer_build.py) for each command below with Python. Run `lint "<plan>"` then `start "<run>" "<plan>" "<repo>"`. Use the returned task order and run branch. A refused command stops the run. If already verified, refresh status and finish.
   Resolve any pending_reviews with [$vafer:review](../review/SKILL.md) before editing. After the gate of a high-risk task use a fresh reviewer, who reads the failing evidence the gate wrote to `<run>/logs/T1-removed.log`. Stop if independent evidence is missing.
3. Process one task at a time, in plan order. Skip done tasks, parked tasks, their dependents and files held by parked tasks. Read the task's block in the plan, the spec and Covers. Write the failing test first and edit only declared files. Run `gate "<run>" --tasks T1` with the actual task ID. The gate reruns the test with the task's non-test files put back, then with new Python functions emptied if needed, and refuses a test that still passes. So assert the new behaviour itself. The gate owns commits. For a blocked attempt append `--blocked T1`.
4. On a first failure use [$vafer:debug](../debug/SKILL.md) once within the task's files. Record evidence in `<run>/logs/T1-debug.md`, then gate again. A task listed in retrying starts with this one attempt. Park a second failure. Continue independent work.
5. With commits to review, run `package "<run>"`. Read the actual diff, spec and test assertions. Write `review.json` using the [review format](../../../README.md#verification) with the full returned head, specific evidence per criterion, an entry under `proof` for every task that `package` lists as weak, after reading its test, and any findings with file, line, severity, claim and evidence. Judge the reason of each exempt task. Disclose a same-session review. Leave unverified criteria out. If independent review is required and unavailable, report INCOMPLETE.
6. Use [$vafer:verify](../verify/SKILL.md) on this run, including partial runs. Show the user `<run>/card.md`, the summary that `status` writes with the evidence per requirement, translated if they want. It is also the text to paste into a pull request. Report issues and make no delivery claim without PASS. Use [$vafer:finish](../finish/SKILL.md) for a read-only closeout. Do not push or merge unless requested.
