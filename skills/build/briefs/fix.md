# Fix the review findings

The review of this branch left the points below open. You correct them once, in the working tree {{repo}}. Nobody else writes there while you work.

Plan: {{plan}}
Spec: {{spec}}
Files you may create, edit or delete, relative to the working tree: {{files}}

## Open points
{{items}}

## How to work

- Check each point against the code before you change anything. A reviewer can be wrong. Leave correct code as it is and write down why the point does not hold.
- For a point that holds, write a test that fails because of it, in that code's test file. Then make the smallest change that solves it, and leave everything else alone.
- Write one line per point into {{notes}}: solved, with the name of its test, or rejected, with the reason. It is the only extra file you may write.
- Run the project's own formatter and linter on your files before the gate, when there are any.
- Leave git to the gate: no add, commit, stash, reset, restore, checkout or clean. Create no worktree and nothing outside the working tree.

## Finish

Read the result of your own test run first, then start the gate in a command of its own. Run it once, from the working tree, even if you rejected every point:

    {{gate}}

It runs the tests of each task whose files you changed, or the whole suite if that had failed, runs them again without your correction and makes one commit. That can take minutes. Give your shell tool its longest timeout, or wait for it in the background. When your shell gave up on a gate that may still be running, start the same command again: it waits for the first one and returns its result.

- Exit 0: the correction is recorded. Change nothing more and report pass.
- Exit 1: the correction failed. It is saved beside the logs and taken out of the tree. Stop and report fail with the printed reason.
- Exit 2: the gate refused and recorded nothing. If the message names a file that you or your own test run wrote by accident, delete it and run the gate again. Otherwise stop and report refused with the message.

For a point that no test can notice, such as a wrong sentence in a document, add `--exempt "<reason>"` to the command. The next reviewer judges that reason.
When `git log` shows that commit messages follow a fixed form, add `--message "<message in that form>"`. Write reasons and messages without double quotes, backticks and dollar signs: a shell acts on those.
