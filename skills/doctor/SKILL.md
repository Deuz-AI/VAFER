---
name: doctor
description: Use when a user wants to know what VAFER did, why it created a folder or where a run stopped (oturum tanısı, klasörü neden açtı).
metadata:
  suite: vafer
  module: doctor
  version: 0.1.0
---

# VAFER Explain a run

Run `python "<this skill's folder>/../build/scripts/vafer_build.py" doctor "<run>"` on the selected project run. If unspecified, identify it from the current branch, matching repository and plan. Ask only if ambiguity remains.

Stay read-only. Compare events, run.json, task IDs, ledger and Git worktrees. Give a short timeline with command role, time, version, branch, actor, reason and source locations. Distinguish a folder from a checkout. Use unknown for absent or damaged records. Do not infer who ran an unrecorded command. Do not read or display secret files or export session transcripts. Route a reproducible code issue to vafer:debug.
