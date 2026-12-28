---
name: finish
description: Use when a run or branch is done or was cut off and the user wants to merge it, open a pull request, see what is left over, or learn what VAFER did and why a folder exists (işi kapat, PR aç, kalan dosyalar, oturum tanısı, klasörü neden açtı).
metadata:
  suite: vafer
  module: finish
  version: 0.2.0
---

# VAFER Close or explain a run

Take the run the user names. Otherwise look in `.vafer/build/` for the one whose branch is checked out, and ask when several fit. Follow the checkout rules in `../build/references/workspace.md`.

## See where it stands

```sh
python "<this skill's folder>/../build/scripts/vafer_build.py" finish "<run>"
python "<this skill's folder>/../build/scripts/vafer_build.py" status "<run>"
```

`finish` only reads. It lists branches, worktrees, uncommitted and ignored files and the recorded steps. `status` works out the verdict for the current commit and writes `verify.json` and `card.md` in the run folder.

- **What is left?** Give the verdict with its reasons, open and parked tasks, uncommitted files, ignored folders and worktrees. Name paths, not contents.
- **What did VAFER do, why does this folder exist, where did it stop?** Use `finish` alone. Tell the recorded steps in order, with time, task, result and reason. Say whether a folder is a run folder or a second checkout. Where a record is missing or damaged, say "unknown". Leave secret files and session transcripts closed.
- **A folder without `run.json`** never started a build. Explain it by its place, `.vafer/<purpose>/<date>-<name>`, and its files: design writes `spec.md`, plan `plan.md`, debug `debug.md`, verify `verify.json`, research `report.md`, brainstorm `brainstorm.md`.

## Close the branch

Run `status` now, because an earlier result belongs to an earlier commit. Show the card in a few lines.

**PASS.** Ask one question and put the choice you recommend first. A choice the user already made in the request counts.

1. Merge into `<from>` on this machine
2. Open a pull request
3. Keep the branch as it is

Recommend the pull request when the history shows merged pull requests, otherwise the merge. `from` in the `finish` output is the branch the run left. When it is null, the run worked on a branch that already existed, or it comes from 0.9, which did not record it. Then offer push, pull request or keep.

**FAIL or INCOMPLETE.** Name the next check and keep the branch. If the user wants to share it anyway, open a draft pull request, whose card shows the open points.

**No run.** A branch built without VAFER has no verdict and no card. Name uncommitted files and ask what should happen to them. Run the full suite:

`python "<this skill's folder>/../verify/scripts/vafer_verify.py" . --scope full --command "<the suite>"`

Without a PASS, report what failed and keep the branch. After a PASS ask the question above. `<from>` is the branch this one started from, mostly the remote's default branch. Check it with `git merge-base` and name it in the question. Write the pull request text from the commits: what changes for whom, and how it was tested.

### Merge

```sh
git fetch                                  # when <from> has an upstream
git switch --no-overwrite-ignore '<branch>'
git switch --no-overwrite-ignore '<from>'
git merge --ff-only --no-overwrite-ignore '@{u}'  # when it is behind its upstream
git merge --no-ff --no-commit '<branch>'
<the suite command>                        # when <from> has commits that <branch> lacks
git commit --no-edit
```

If Git names a file that it would overwrite, stop and report it: it has no copy of the user's version. On a conflict or a failed suite, run `git merge --abort`, switch back and report the files or tests. Push `<from>` only when the user asks for it.

### Pull request

```sh
git push -u origin '<branch>'
gh pr create --base '<from>' --title "<the goal in one line>" --body-file "<run>/card.md"
```

A shell acts on quotes, backticks and dollar signs, so write the title without them. Everybody who can see the repository will read the text, so look through it first for user names in paths, addresses and keys. If the repository has a pull request template, follow it and put the card below. When `from` is null, leave out `--base`, and GitHub takes the default branch. Without `gh`, give the address that `git push` prints and the path of the card. Without a remote, offer the merge or keeping. Report a rejected push and stop there.

### Keep

Name the branch, its last commit and the run folder.

## What stays

The branch, the run folder, uncommitted work, ignored files and other worktrees stay where they are, also after a merge. No reset, stash, clean or forced push. Delete the branch with `git branch -d '<branch>'` when the user asks for it.

Never suggest discarding work. When the user asks for it, list the commits and the files that exist nowhere else, and go on only after a yes to that list.
