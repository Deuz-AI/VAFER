# Changelog

## 0.10.0

Build checks that every test really notices its change, and needs far fewer agents for it. Eleven skills cover what thirteen did.

### Build

- **A test has to notice its change.** When a task's test passes, the gate puts the code back for a few seconds and runs the test again. If it still passes, the task is refused and nothing is committed. When Python code breaks in that run before a test can judge it, as with a new module, the gate empties the functions that the task added or changed and tries again.
- **Weak evidence is visible.** When a test breaks without the change before it checks anything, for example because a file is missing, a reviewer has to read it before the run can pass.
- **A run without tests is no pass.** This now holds for Jest, Vitest, Playwright, Bun, Node, pytest, Go, .NET, Maven and others when a filter matches nothing or everything is skipped. Only a plain `go test` does not say that every test skipped itself.
- **One card per run.** `status` writes `card.md` with every requirement, its task, commit, test evidence and review, and the open points below. You can use it as a pull request description: a weak test shows the name of its error without the message, paths in the project are relative, your home folder is `~`, and no `@name` notifies anybody.
- **Fewer agents.** The agent that writes the code also runs the gate. Seven tasks take 9 agents instead of 16.
- **Findings are fixed in the same run.** High and medium ones get one correction with a test, in at most two attempts, and a fresh reviewer reads it.
- **A rejected task gets a second chance.** When the independent review of a high-risk task rejects it, the task is open again, once, with the reviewer's evidence in its instructions. The new version needs a new review. After a second rejection the run stays INCOMPLETE.
- **Small plans need no workflow.** Up to three tasks are built in your session, with one fresh agent for the review. The same way is used when the Workflow tool is missing.
- **A parked task no longer stops the others.** Only tasks that need it or share a file with it are left out. Its unfinished edits are saved as a patch in the run folder and its files return to the last commit.
- **Your commit hooks can stay.** When a hook formats the files of a task, whether it stages them or not, the gate tests the formatted files once more and keeps the commit. When your project wants a certain form of commit message, the agent uses it. When a hook refuses a commit, nothing stays staged.
- **Your last line on every commit.** When you want a fixed line such as `Co-Authored-By: Name <mail>` at the end of each commit, `start --trailer "<line>"` takes it once for the whole run. Nobody has to change a commit afterwards, so the card keeps naming the commits that are on your branch.
- **Test output is no obstacle.** A new report or screenshot that a test run writes, and that `.gitignore` does not name, moves into the run folder. The card names it, in case it belongs in the branch.
- **Your files stay.** No command removes a folder that was there before or replaces an earlier copy of a moved file. When a test changes a tracked file outside its task, the gate names it and moves nothing. An edit you make to a file of the task while the gate has the old version in place is kept as a git blob and named in the result.
- **One gate at a time.** A second `gate`, `package` or `start` in the same checkout waits for the first. A second gate for the same task returns the result of the first. When a gate dies between its commit and its record, the next command adds the record.
- **No file goes missing.** A task that declares a file your `.gitignore` covers is stopped with the reason. It used to pass without that file in the commit. Names with square brackets, such as `app/[slug]/page.tsx`, are allowed now. `*` and `?` are not.
- **Go on after a usage limit.** `start` accepts the half-finished edits of the next task and continues with it. For a correction that was cut off it names the command that continues it. It also says so at once when git has no name and email to commit with.

### Skills

- **finish** closes a branch. After a PASS it offers a merge, a pull request or keeping the branch. The merge brings the starting branch up to date first and stops before it would overwrite an ignored file. For a branch you built without VAFER it runs the full suite and then offers the same. It also explains what a run did, which used to be `vafer:doctor`.
- **design** answers with a proposal and asks only about decisions that are hard to undo.
- **review** also takes comments you received and checks each one in the code before anything changes. Each fix is a local commit of its own.
- The rules of `vafer:workspace` are now [one page](skills/build/references/workspace.md) that the other skills follow. There is nothing to call any more.
- With superpowers installed too, a skill you name wins. Otherwise VAFER covers the situations in its table.
- [`evals/`](evals/README.md) holds 39 prompts in Turkish and English that test whether the right skill opens.
- **verify** leaves no folder behind when you only want to know whether a command passes. Ask for a record to keep the log.

### Measured

- On three jobs in Turkish and English, VAFER and superpowers 7.1.0 passed the same hidden tests. VAFER was faster and cheaper on a new feature, where it skipped its full build, and slower and more expensive on a small tool, where it ran it. The [record](docs/history/v0.10.0-comparison.md) lists every session and the limits.
- All 39 prompts for the skill selection passed.

### Upgrading from 0.9

- Use `/vafer:finish <run>` instead of `/vafer:doctor <run>`. The script command `doctor` still works. `/vafer:workspace` is gone, and the other skills follow its rules by themselves.
- Plans keep their format. The new line `Proof: exempt: <reason>` marks a task that no test can notice, such as a refactor or a text change.
- `status`, `doctor` and `finish` read runs from 0.9. Start a new run folder for work that is left over.
- `lint` and `start` print no waves any more, and `--width` is gone. `start` leaves out the task texts, and `brief` prints them.
- A task that is refused because its test passes without the change needs a better test. Writing the code again does not help.

## 0.9.0

VAFER works in the current checkout. A feature branch does not need an extra folder. No sibling checkout, cloned project or copied environment is implicit. Ask for isolation explicitly and include the intended location in the plan. Independent readers can work in parallel. Only one task writes to a checkout at a time.

Workflow progress shows a goal, an action and a task title. Turkish examples include `Plandan Teslime · CSV dışa aktarımı`, `T1 · Uygula · Başlık satırını ekle` and `T1 · Testleri çalıştır`. Research labels use section titles. Evaluation labels hide the prompt version. Claude's static phase headings use English. Codex uses the same vocabulary in its skill selector and progress messages.

### Upgrading to 0.9

Use `.vafer/build/<run>` for Build. Standalone verification uses `.vafer/build/<run>/targeted` or `.vafer/build/<run>/full`. Old custom output locations remain untouched. Read their records before preparing a new plan. A stopped task cannot be tried a third time. If another task left unrelated edits, preserve them and reconcile the changes before continuing. Cargo runs with no executed tests are incomplete even on exit zero.

Set `Risk: high` for sensitive tasks independently of effort. Save a failing regression log, run the gate, then have a fresh reviewer write the [task review](skills/review/SKILL.md) for that commit. Missing or stale evidence blocks delivery. Independence is an attestation by the reviewer. VAFER cannot authenticate an agent from a local JSON file.

`doctor` and `finish` inspect the current run without deleting files. They report Git state and recorded VAFER actions. Historical activity outside VAFER may be unknown. For an external research report, `build --share` writes a separate copy with local source paths withheld. Check the text for private data before sharing.

### Upgrading from 0.7

Old plans without numbered acceptance criteria still work. A named spec must exist. A run from an older version has no input fingerprint. Start a fresh folder with a plan for the remaining work if the fingerprint is missing or the plan or spec changes. Never reuse earlier task records for changed inputs.
