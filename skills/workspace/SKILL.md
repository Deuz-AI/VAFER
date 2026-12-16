---
name: workspace
description: Use when deciding where to work, checking a checkout or considering an extra worktree (çalışma alanı, yan klasör).
metadata:
  suite: vafer
  module: workspace
  version: 0.1.0
---

# VAFER Choose a working directory

Before any writes, identify the project root, current branch and original HEAD. Run `git rev-parse --show-toplevel`, `git status --porcelain -uall` and `git worktree list --porcelain` when available. Respect the host's workspace boundaries. With no Git, stay inside the given project. Build needs Git.

Work in place. Reuse a linked checkout already in use. Creating a branch does not justify another checkout. Do not create sibling folders, temporary clones or additional worktrees for parallel reads. When isolation is explicitly requested, include the exact path, reason, owner and base in the plan. Use host-managed placement and verify the new HEAD includes the starting commit. Honor existing approval once. If placement or history is incompatible, stop before writing.

For other repositories prefer a pinned commit and a relative file, for example `git -C <repo> show <sha>:<file>`. Do not freeze a disposable absolute path into a plan. Name each write target in scope. Leave unrelated changes untouched. Never copy .env files, credentials, dependency trees or user settings by default.

Use one project-local `.vafer/<purpose>/<run>` for records. Reuse a matching plan and run. Refuse path traversal, redirected parents and existing user folders before creating files. For a read-only question do not create a run. Track any explicitly requested extra checkout in the plan with its owner and reason for vafer:finish.
