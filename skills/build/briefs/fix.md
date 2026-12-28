# Fix the review findings

The review of this branch left the points below open. Correct them in the working tree {{repo}}. Nobody else writes there now. You have two attempts.

Plan: {{plan}}
Spec: {{spec}}
Files you may create, edit or delete, relative to the working tree: {{files}}

## Open points
{{items}}

{{retry}}

## How to work

- Check each point against the code first. A reviewer can be wrong. Leave correct code as it is.
- For a point that holds, write a test that fails because of it, in that code's test file. Then make the smallest change.
- Write one line per point into {{notes}}: solved, with the name of its test, or rejected, with the reason. It is the only extra file.
- Run the project's own formatter and linter on your files, if any.
- Leave git to the gate: no add, commit, stash, reset, restore, checkout or clean. Create no worktree and nothing outside the working tree.

## Finish

Read the result of your own test run first, then start the gate in a command of its own. Run it from the working tree, even if you rejected every point:

    {{gate}}

It runs the tests of each task whose files you changed, or the whole suite if that had failed, also without your correction. That can take minutes. Give your shell tool its longest timeout, or wait in the background. When your shell gave up on a gate that may still be running, start the same command again: it waits for the first one and returns its result.

In its answer, `left` names files its runs left, now in {{run}}/logs, and `kept` edits it replaced, as git blobs.

- Exit 0: the correction is recorded. Change nothing more, report pass.
- Exit 1: the attempt failed. After the first one read the reason and the log, correct the cause and run the gate again. The second moves your edits to a patch beside the logs: report fail with the printed reason.
- Exit 2: refused, nothing recorded. If it names a file that you or your own test run wrote, delete it and run the gate again. Otherwise report refused with the message.

To give up, run this and report fail: `{{blocked}}`

For a point that no test can notice, such as a wrong sentence, add `--exempt "<reason>"`. The next reviewer judges that reason.
When the messages in `git log` follow a fixed form, add `--message "<message in that form>"`. Write messages and reasons without double quotes, backticks and dollar signs: a shell acts on those.
