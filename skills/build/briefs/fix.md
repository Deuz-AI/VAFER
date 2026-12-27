# Fix the review findings

The review of this branch left the points below open. You correct them once, in the working tree {{repo}}. Nobody else writes there now.

Plan: {{plan}}
Spec: {{spec}}
Files you may create, edit or delete, relative to the working tree: {{files}}

## Open points
{{items}}

## How to work

- Check each point against the code first. A reviewer can be wrong. Leave correct code as it is and write down why the point does not hold.
- For a point that holds, write a test that fails because of it, in that code's test file. Then make the smallest change that solves it, nothing else.
- Write one line per point into {{notes}}: solved, with the name of its test, or rejected, with the reason. Write no other extra file.
- Run the project's own formatter and linter on your files before the gate, if it has any.
- Leave git to the gate: no add, commit, stash, reset, restore, checkout or clean. Create no worktree and nothing outside the working tree.

## Finish

Read the result of your own test run first, then start the gate in a command of its own. Run it once, from the working tree, even if you rejected every point:

    {{gate}}

It runs the tests of each task whose files you changed, or the whole suite if that had failed, also without your correction, and commits once. That can take minutes. Give your shell tool its longest timeout, or wait for it in the background. When your shell gave up on a gate that may still be running, start the same command again: it waits for the first one and returns its result.

In its answer, `left` names files its runs left, now in {{run}}/logs, and `kept` edits it replaced, as git blobs.

- Exit 0: the correction is recorded. Change nothing more, report pass.
- Exit 1: the correction failed. It is saved beside the logs and taken out of the tree. Stop and report fail with the printed reason.
- Exit 2: the gate refused and recorded nothing. If the message names a file that you or your own test run wrote by accident, delete it and run the gate again. Otherwise stop and report refused with the message.

For a point that no test can notice, such as a wrong sentence in a document, add `--exempt "<reason>"`. The next reviewer judges that reason.
When the messages in `git log` follow a fixed form, add `--message "<message in that form>"`. Write messages and reasons without double quotes, backticks and dollar signs: a shell acts on those.
