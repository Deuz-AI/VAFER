---
name: finish
description: Use when work ends or is interrupted and the user wants to inspect remaining work, branches or cleanup (işi kapat, kalan dosyalar).
metadata:
  suite: vafer
  module: finish
  version: 0.1.0
---

# VAFER Close out a run

Run `python "<this skill's folder>/../build/scripts/vafer_build.py" finish "<run>"` for a read-only inventory. Compare recorded paths with the plan and any host-managed worktrees. Report dirty files, ignored directories, branch, unmerged work and interrupted tasks. Keep records for resume. For delivery separately require current vafer:verify evidence.

Default to keep. Never implicitly delete or force-remove a checkout. Do not remove ignored work, copy environment files, reset, stash or discard. If asked about cleanup, inspect untracked and ignored files first. Report paths without contents. When ownership, integration or approval is unclear, leave them in place. Only offer publish or merge after PASS and explicit permission.
