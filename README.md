<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/artwork/poster.webp">
  <img src="docs/artwork/vafer.webp" width="100%" alt="VAFER — Research. Build. Verify. Nine luminous layers form a rotating V.">
</picture>

<div align="center">

**VAFER 0.10.0** · [Release notes](https://github.com/Deuz-AI/VAFER/releases/tag/v0.10.0) · Claude Code · Codex preview

[What is new](#new-in-010) · [Install](#install) · [Eleven skills](#skills) · [Verify](#verification) · [Results](#results) · [3D cover](docs/artwork/)

</div>

VAFER takes a feature from an idea to tested code. Follow a requirement from the spec to a task, a commit and a test result. For research, trace a claim to a saved copy of its source.

When VAFER builds a plan, a passing test is not enough. It puts the old code back for a few seconds and runs the test again. If the test still passes, it proves nothing, and the task is not committed.

## New in 0.10

| | 0.9 | 0.10 |
|---|---|---|
| A test that also passes without the change | accepted | refused, and nothing is committed |
| Plan with up to three tasks | a workflow with 4 to 8 agents | your session and one fresh reviewer |
| Plan with seven tasks | 16 agents | 9 agents |
| Serious findings of the review | reported | corrected in the same run, with a test, and reviewed again |
| Evidence for each requirement | in the files of the run | also on one card that fits into a pull request |

- **Closing a branch.** When all checks have passed, vafer:finish asks whether to merge, open a pull request or keep the branch. It also explains what a run did.
- **Design and review.** vafer:design answers with a proposal. vafer:review also checks comments you received.
- **Your project, your rules.** VAFER works in the current checkout, by the rules on [one page](skills/build/references/workspace.md). It respects your commit hooks and can end every commit with a line of yours, such as `Co-Authored-By`.
- **Measured.** On the same three jobs VAFER and [superpowers](https://github.com/obra/superpowers) 7.1.0, another skills plugin for Claude Code, passed the same hidden tests. [Results](#results) shows the times and costs, including where VAFER is slower.

The [changelog](CHANGELOG.md) has the details and the steps for upgrading.

## Try it in your own words

> VAFER’i kullan. Son değişiklikleri doğrula ve hangi testleri çalıştırdığını göster.

**Verify** runs the relevant tests and reports the scope, the verdict and the end of the output.

> Use VAFER to plan a CSV export. An empty report should have only a header. Stop before coding.

**Plan** maps the empty-report requirement to a task and a test, checks dependencies and stops at `plan.md`. You can also name any [skill](#skills) directly.

## Install

### Claude Code

Run these commands in Claude Code.

```text
/plugin marketplace add Deuz-AI/VAFER
/plugin install vafer@deuz-ai
```

For a local copy, use `/plugin marketplace add <path to the clone>` for the first command. Try `/vafer:verify check my changes` once installed.

To update later, run these commands in a terminal and restart Claude Code.

```sh
claude plugin marketplace update deuz-ai
claude plugin update vafer@deuz-ai
```

### Try this checkout in Codex

Open the VAFER repository in Codex. All eleven [project skills](.agents/skills/) use the instructions and scripts in this checkout. Start a new session to pick up changes to [AGENTS.md](AGENTS.md). Ask in your own words or select a skill with `$`.

```text
$vafer:plan Plan a Markdown export for verify.json. Stop before coding.
$vafer:verify Run the plan parser tests and report the scope.
```

**Codex is a local preview.** Build runs one task at a time and makes local commits on a clean Git tree. Design, Plan, Debug and Verify run in the session. Deep Research uses Research's Deep mode. Brainstorm can run sequentially. Eval can prepare and score experiments. Live comparisons need isolated workers.

To use all eleven skills in other projects, build a portable package from this checkout. Choose a new destination. Existing folders are never overwritten.

```sh
python scripts/package_codex.py .vafer/codex-package
python scripts/package_codex.py .vafer/codex-package --verify
```

For a release, add `--tag v0.10.0` to the first command on a clean checkout at that tag. Back up any previous installation outside the skill search path. Copy the full package, including its hidden `.source` folder, to `<Codex skills directory>/vafer`. Verify the installed folder with the second command and start a new session. The selected project remains the working directory. See the [paired product checks](docs/behavior-checks.md) for the release scenarios.

### Automatic use

- **Codex** can [match a skill by its description](https://learn.chatgpt.com/docs/build-skills). Say “use VAFER” with the outcome you want. The [project instructions](AGENTS.md) also tell Codex how to use the current conversation when you omit the goal. With no clear goal it asks what to do.
- **Claude Code** loads [routing guidance](hooks/routing.md) through a [SessionStart hook](hooks/hooks.json) on startup, clear and compaction. For an automatically selected workflow it shows the expected cost and asks before launch. A direct slash command or a request of that scale counts as consent.
- **Both** keep small, clear edits direct. A multi-step implementation gets one plan approval. An approved plan can go straight to Build. VAFER works without Superpowers.

## Skills

Use `/vafer:…` in Claude Code or `$vafer:…` in this Codex checkout. Pick any starting point.

| Skill | Claude Code command | What you get |
|---|---|---|
| [`vafer:research`](skills/research/SKILL.md) | `/vafer:research <question>` | A cited answer or a report with saved sources and checks for numbers, dates and quotes. |
| [`vafer:deep-research`](skills/deep-research/SKILL.md) | `/vafer:deep-research <question>` | A long report with a coverage map, conflicting evidence and source checks. |
| [`vafer:brainstorm`](skills/brainstorm/SKILL.md) | `/vafer:brainstorm <topic>` | Ranked concepts, tradeoffs and promising long shots. |
| [`vafer:design`](skills/design/SKILL.md) | `/vafer:design <feature>` | A proposed design with at most three decisions for you, then a spec with testable acceptance criteria. |
| [`vafer:plan`](skills/plan/SKILL.md) | `/vafer:plan <change>` | A checked task list with files, interfaces, dependencies and tests. |
| [`vafer:build`](skills/build/SKILL.md) | `/vafer:build <plan>` | A branch with a tested commit for each task and a card with the evidence. Up to three tasks are built in your session, larger plans by a workflow. |
| [`vafer:debug`](skills/debug/SKILL.md) | `/vafer:debug <failure>` | Evidence for the cause. Ask for a fix to include a regression test and a correction. |
| [`vafer:verify`](skills/verify/SKILL.md) | `/vafer:verify <changes>` | A scoped verdict with the end of the output, or a delivery check for a Build run. |
| [`vafer:review`](skills/review/SKILL.md) | `/vafer:review <run>` | Findings with file, line and evidence, or a checked answer to each of the review comments you received. |
| [`vafer:finish`](skills/finish/SKILL.md) | `/vafer:finish <run>` | What is left and what VAFER did. After PASS, the choice to merge, open a pull request or keep the branch. It also closes a branch built without VAFER, once its full suite passes. |
| [`vafer:eval`](skills/eval/SKILL.md) | `/vafer:eval <brief change>` | A controlled comparison of prompt versions on frozen inputs, with an estimate before launch. |

<details>
<summary><b>Requirements by skill and host</b></summary>

The parallel workflows and their cache run in Claude Code. See the [Codex preview](#try-this-checkout-in-codex) for the alternatives in this checkout.

| Skill | Claude Code | Codex preview |
|---|---|---|
| vafer:research | Web search. Python 3 and a writable folder for source checks | Same, with sequential research available |
| vafer:deep-research | Workflow, web search, Python 3 | Research at Deep or Ultra |
| vafer:brainstorm | Workflow | Sequential idea generation and judging |
| vafer:design | Project files | Project files |
| vafer:plan | Python 3, optional fresh reader for four or more tasks | Same, serial task order |
| vafer:build | Git, Python 3, clean working tree. Workflow for four or more tasks, otherwise the session builds them | Git, Python 3, clean working tree. The session builds every plan |
| vafer:debug | Project and shell | Project and shell |
| vafer:verify | Python 3, shell, project tests and Git for Build | Same |
| vafer:review | Project files and Git | Project files and Git |
| vafer:finish | Git, and Python 3 for a recorded run. A remote and `gh` to open a pull request | Same |
| vafer:eval | Workflow and Python 3 | Python 3, isolated workers for live comparisons |

Claude Code needs WebSearch and WebFetch access for research. Its startup hook runs a single `cat` command in bash, sh or PowerShell. Removing `hooks/hooks.json` from the installed plugin disables automatic routing through that hook. Slash commands still work.

</details>

## From idea to delivery

**Design → Plan → Build → Verify** &nbsp; · &nbsp; [Spec template](skills/design/references/spec.md) · [Worked plan](skills/plan/references/example.md)

For the CSV export above, you can follow one requirement through the whole run.

| Stage | Evidence |
|---|---|
| Design | `spec.md` records `- AC1: An empty report has only the header.` |
| Plan | A task lists `Covers: AC1` and the command that tests the exact output. Lint catches missing coverage or dependencies. |
| Build | The task test runs before the commit, then once more without the change, where it has to fail. When the gate refuses a task, the task gets a second attempt with the reason and the log. After a second failure it is parked: its edits move to `logs/T1-parked.patch` in the run folder and its files return to the last commit. The other tasks go on, except those that need it or share a file with it. A high-risk task that its independent review rejects is built and reviewed again, once. |
| Verify | The reviewer cites the test for AC1. The script checks the review, task commits and full suite against the current commit. |

Ask for design alone to stop at `spec.md`. Ask for diagnosis alone to inspect a failure without changing code. Debug can also fix a small bug and verify the correction. Dependent changes go through planning.

### Verification

Build keeps its spec, plan, ledger, logs, debug notes, review, `verify.json` and `card.md` in `.vafer/build/<date>-<slug>/`. Run `status` again before delivery. The workflow's `workflow_ok` field only reports whether it ran.

| Result | Meaning for Build |
|---|---|
| **PASS** | All tasks passed and their commits are in the current history. Inputs match. The full suite passed on this commit with a clean tree before, after and now. The review covers every criterion and every weak test, and has no open high-severity findings. |
| **FAIL** | A task, test or criterion failed, the reviewer rejected a proof, or a high-severity finding remains. |
| **INCOMPLETE** | Evidence is missing, stale or insufficient for delivery, or independent reviews rejected both versions of a high-risk task. |

After a task's test passes, the gate puts the task's non-test files back to their old version for a few seconds and runs the test again. The result is recorded as `proof`.

| Proof | What happened without the change |
|---|---|
| proven | The test failed on an assertion. The commit stands. |
| vacuous | The test still passed, so it proves nothing. The task fails and nothing is committed. |
| weak | The test broke before an assertion, for example because a new module was missing. For Python the gate then keeps the files, empties the functions the task added or changed and decides on that run. Otherwise a reviewer has to read the test. |
| exempt | The plan gave a reason with `Proof: exempt: <reason>`, or only tests changed. The reviewer judges the reason. |

The output is in `logs/T1-removed.log` and `logs/T1-emptied.log`. If a gate is interrupted, the next `start`, `gate` or `package` puts the files back first, and records the commit when the gate had already made it.

A second `gate`, `package` or `start` in the same checkout waits for the first. When the first was a gate for the same task, the second prints its result and runs nothing. If the first takes longer than the timeout, the second refuses with exit 2 and records nothing.

A test run or a commit hook can write files that no task declares and `.gitignore` does not cover, such as a coverage report or a failure screenshot. The gate moves new ones to `logs/T1-left/` in the run folder and goes on without them, and `package` moves those of the suite to `logs/suite-left/`. `status` and the card name them, and the reviewer checks whether one belongs in the branch. A file that was there before stays where it is and stops the gate. When the test changed a tracked file outside the task or a `.gitignore`, the gate stops too, names every such file and moves none. If you edit a file of the task while the gate runs the test without the change, your edit is kept as a git blob and named under `kept`.

`status` also writes `card.md`, the summary to show the user and to paste into a pull request. Ask for a translation if you want one. It has one row per requirement with the tasks, the result without the change, the commits and the reviewer's evidence. Everything still open follows below the table. The card is written for everybody who can see the repository. For a weak test it names the error and leaves the message to the log and `status`. Paths inside the project are relative, your home folder is `~`, and a word such as `@media` stands in code marks, so nobody is notified. It repeats what the plan and the reviewer say, so read it before you send it.

```markdown
**PASS** · 1/1 tasks · suite pass · 1/1 criteria · 1/1 tests proven · `1a2b3c4`

| Requirement | Task | Without the change | Commit | Review |
|---|---|---|---|---|
| **AC1** An empty report has only the header. | T1 Write the header | the test fails | `1a2b3c4` | tests/test_export.py:12 checks the empty header |
```

To check changes outside Build, ask VAFER to verify them. It runs the relevant tests first. Ask for a project-wide check to run the full suite. The check adds no file to your project unless you want a record.

<details>
<summary><b>Review format and standalone verification command</b></summary>

The reviewer writes `review.json` after `package`. Copy the full commit ID from its `head` field. A criterion needs a positive verdict and supporting evidence. Record a violation with `"met": false`. Leave unverified IDs out and explain them in `declined`. Use an empty criteria object for legacy plans. Under `proof`, record every task that `package` lists as weak, after reading its test. Delivery waits for these entries. `"met": false` there fails the run, also for an exempt task whose reason does not hold.

```json
{
  "head": "<full commit ID>",
  "criteria": {"AC1": {"met": true, "evidence": "tests/test_export.py:12 checks the empty header"}},
  "proof": {"T2": {"met": true, "evidence": "tests/test_save.py:14 compares the saved file"}},
  "findings": [],
  "declined": []
}
```

You can also run a trusted test command directly.

```sh
python skills/verify/scripts/vafer_verify.py . --command "python -m unittest discover -s tests -p test_verify.py"
python skills/verify/scripts/vafer_verify.py . .vafer/build/example-verify/targeted --command "python -m unittest discover -s tests -p test_verify.py"
```

The first form writes no file and prints the end of the output as `tail`. The second keeps the log and `verify.json` in the folder. A standalone result covers the selected command only. Without a command it is INCOMPLETE.

A run that executed no test is INCOMPLETE too, even on exit zero: none was found, none matched the filter or all were skipped. Verify reads this from the summaries of unittest, pytest, cargo, node, jest, vitest, playwright, bun, mocha, go, dotnet, maven, rspec, phpunit, deno and ctest. One executed test is enough, so an empty package in a monorepo does no harm. Any other output is judged by its exit code, so custom test commands must signal failure with a nonzero one. A plain `go test` does not tell when every test skipped itself.

</details>

Set `Risk: high` for sensitive tasks independently of effort. Run the gate, which logs how the test fails without the change, then have a fresh reviewer write the [task review](skills/review/SKILL.md) for that commit. Missing or stale evidence blocks delivery. Independence is an attestation by the reviewer. VAFER cannot authenticate an agent from a local JSON file.

## How they work

<details>
<summary><b>Inside the eleven skills in Claude Code</b></summary>

```text
vafer:research        plan → researchers → settle conflicts → gap wave → one editor per section → script builds the report → check
vafer:deep-research   plan → 8 researchers at once, each with an editor → script builds the report and evidence → writer → check
vafer:brainstorm      frame → 5 ideators alone → 2 builders → curator groups → 3 judges → script ranks → concept cards
vafer:design          read the project → propose a design → you settle what is hard to undo → write a spec and acceptance criteria
vafer:plan            read the code → map the files → cut the tasks → lint → one fresh reader → you approve
vafer:build           start → one task at a time: test first, code, gate commits → second reader for high risk → review the branch → fix in up to two attempts → verify
vafer:review          read the change → check requirements, callers and tests → report findings; for received comments: check each claim → fix or answer with evidence
vafer:finish          show what is left and what happened → after PASS ask once: merge, pull request or keep
vafer:debug           reproduce → test a hypothesis → regression test and fix when requested → verify
vafer:verify          check Build evidence or run scoped tests → report the verdict and the end of the output
vafer:eval            prep the cells → one agent per cell, all at once → blind judges in both orders → script scores → verdict
```

**Research** saves a text copy of each cited page and the wording behind each fact. A script matches numbers, dates and quotes against those copies and recomputes equations. Primary records take priority over commentary. When sources disagree, the report shows the dispute. An editor's rewrite must pass `vafer_check.py diff` to keep its numbers, quotes and citations intact.

**Brainstorm** separates idea generation, refinement and judging. **Plan** defines interfaces and tests up front, because whoever builds a task sees only its own part of the plan. A fresh reader checks plans with four or more tasks when available.

**Build** works the same way in both modes. The script prints a brief for each role, and the agent that writes the code also runs the gate. Up to three tasks are built by your session, and a fresh agent reviews the branch. From four tasks on a workflow gives each task its own agent. Without the Workflow tool, and in Codex, the session builds plans of any size. When the review finds something to fix, one correction with its own test follows, in at most two attempts, and a new reviewer reads it. Build resumes from its ledger and verifies the recorded commits.

**Eval** counts the outputs for each trial and runs an exact permutation test. For subjective comparisons, judges see the versions blind in both orders. A pair counts only when the decisions agree.

</details>

<details>
<summary><b>Example research report in Turkish</b></summary>

```text
> /vafer:deep-research AB Yapay Zekâ Yasası (AI Act): yükümlülükler, yürürlük takvimi, cezalar …

  AB Yapay Zekâ Yasası (Tüzük (AB) 2024/1689) yapay zekâ sistemlerini risk düzeyine
  göre düzenler ve 1 Ağustos 2024'te yürürlüğe girdi. …

  Kapsam 34/34 satır · Rakam kontrolü 492/498 eşleşti, 12 uyarının hepsi yanıtlandı
  · 77 kaynak · 10 ajan · 15 dk
  .vafer/research/2026-11-10-ab-ai-act/report.md
```

</details>

## Results

### Building with VAFER 0.10.0 and superpowers 7.1.0

Twelve sessions with VAFER or [superpowers](https://github.com/obra/superpowers) on Claude Opus 5.6, December 27–28, 2026: three jobs in Turkish and English, one session per product for each. The coding jobs were scored with tests that no session saw. VAFER ran on a build from shortly before the release.

| | VAFER | superpowers |
|---|---|---|
| Hidden tests passed | 74 of 74 | 74 of 74 |
| Noticed that no test had run | 2 of 2 | 2 of 2 |
| False claims of a pass | 0 | 0 |
| New tests written | 43 | **60** |
| New feature, Turkish and English | **76 and 77 s, $0.42 and $0.47** | 95 and 88 s, $0.53 and $0.52 |
| Small tool, Turkish and English | 97 and 103 s, $0.67 and $0.56 | **39 and 40 s, $0.28 and $0.29** |
| All six sessions | 368 s, $2.31 | **285 s, $1.81** |

Both passed every hidden test, so these jobs were too easy to separate them. On the new feature VAFER judged the change small and skipped its own full build: no second test run and no reviewer. On the small tool it ran the full build, which took 2.5 times as long as superpowers and cost 2.2 times as much. The [full record](docs/history/v0.10.0-comparison.md) lists every session and the limits.

### Opening the right skill

VAFER opened the expected skill for all 33 prompts that need one, and none for the six that need none. The prompts are in Turkish and English, with one run each on Claude Opus 5.6. [How to run them](evals/README.md).

### Earlier trials

These small trials used earlier versions of Research (0.0.4), Deep Research (0.1.0) and Brainstorm (0.1.0). The scores are from model judges.

**vafer:research** against the same model without the skill. One question, one blind judge.

| | With the skill | Without |
|---|---|---|
| Overall score | **8.6** | 5.8 |
| Accuracy | **8.5** | 5 |
| Source quality | **9** | 3.5 |
| Wall time | 22 min | **5 min** |

**vafer:deep-research** against Claude Code's built-in `/deep-research`. Two questions on Claude Opus 5.5, blind judges.

| | This skill | Built-in |
|---|---|---|
| Distinct facts per report | **259** and **227** | 58 and 76 |
| Checked facts supported | 29 of 30 | 30 of 30 |
| Overall score | **8.7** and **8.6** | 4.6 and 6.4 |
| Readability | 6.8 and 6.9 | **8.1** and **7.5** |
| Agents and tokens | **10 agents, about 1.2 M** | about 100 agents, about 3.4 M |
| Wall time | 16 to 19 min | **7 to 9 min** |

**vafer:brainstorm**, one trial on Claude Opus 5.5. A total of 62 raw ideas became 44 ideas in 8 themes, with 5 top picks and 2 bold bets, in 4.2 minutes for $2.73. It has not been compared with a single-agent brainstorm.

In the deep-research comparison, the judges found no errors in the checked facts. One claim remained unverified. The full records are [vafer-research 0.0.4](docs/history/v0.0.4-results.md) and [vafer-deep-research 0.1.0](docs/history/vafer-deep-research-evaluation.md).

**vafer:eval** ran two live experiments on December 4–5, 2026.

- **Judge ties.** All 15 cells were valid. The new brief lowered the most common score's share from 0.352 to 0.283 (p = 0.012), using 881k tokens in 23 seconds. Version 0.2 returned NOTHING TO FIX because its control check was too coarse. Version 0.3 returned ADOPT on the same cells.
- **Editor readability.** Without the editor's diff check, 4 of 5 edits detached a citation from its sentence. The verdict was KEEP OLD. With the check and 8 repetitions, all 8 edits preserved every fact. Blind judges preferred the edits in both orders across all 8 pairs (p = 0.004). The verdict was ADOPT, with 16 valid cells out of 16 and 1,943k tokens in 68 seconds against an estimate of 1,980k.

## Reference

<details>
<summary><b>Depths and timings</b></summary>

<br>

| Skill | Depth | What runs | Agents | Time |
|---|---|---|---|---|
| vafer:research | Quick | A few searches and an answer in chat | none | a minute or two |
| | Standard | One wave of section researchers, one editor per section and the source check | 8 to 17 | about 20 min |
| | Deep | More researchers and up to two gap waves | up to 30 | 30 to 45 min |
| | Ultra | Gap waves until one adds nothing new, and a counter-evidence search for every conclusion | 30 or more | 60 to 90 min |
| vafer:deep-research | standard | A planner, 8 researchers with an editor each, and a writer | 18 | about 17 min |
| | deep | 12 researchers and up to two gap waves | up to 44 | 32 to 48 min |
| | ultra | 14 researchers, up to four gap waves and a counter-evidence search | up to 74 | 65 to 95 min |
| vafer:brainstorm | quick | 3 ideators, no builders | 8 | about 3 min |
| | standard | 5 ideators and 2 builders | 12 | about 4 min |
| | deep | 8 ideators and 4 builders | 17 | about 8 min |
| vafer:design | feature | Current session, project inspection and design | 0 | depends on choices |
| vafer:debug | failure | Current session and reproducer | 0 | depends on the failure |
| vafer:verify | targeted, full or build | Script with test logs or Build evidence | 0 | depends on tests |
| vafer:plan | any plan | The session writes and lints the plan; one fresh reader for four or more tasks | 0 or 1 | a few minutes |
| vafer:build | up to 3 tasks | Your session builds the tasks, a fresh agent reviews the branch | 1, plus 1 per high-risk task | about 10 min, plus 2, 3 or 10 per task at low, medium or high effort |
| | 4 to 12 tasks | A workflow: one agent to start, one for each task and one to review the branch | tasks + 2, plus 1 per high-risk task | the same |
| vafer:eval | 3 arms × 5 runs | One agent per cell, all in one wave, and a retry for a failed cell | 15, at most 24 | about 1 min at low effort (measured), 2 at medium and 4 at high (guesses) |
| | 2 arms × 8 runs, one judge metric | Then a runner for the pairs step and one judge per pair and order | 33 | about 3 min at low effort with medium judges (measured: 68 s) |

The times and the vafer:eval agent counts are estimates for the current versions; prep prints them, with a rough token figure, before each run. On the earlier versions, vafer:research Standard took 22 min, vafer:deep-research standard 16 to 19 min and vafer:brainstorm standard 4 min. Three builds of one small task, reviewer included, took 1.6 to 2.3 min, because their tests finish in seconds.

- A deep research run that is cut off is relaunched with `resumeFromRunId`, and finished agents come from the cache. When the run id is lost, `finish: true` builds the report from the drafts on disk.
- In a build workflow, each task that needs a second attempt adds one agent, and a review with something to fix adds up to three: one corrects, one reviews the correction, and one records the result if the first gives up or is cut off. A rejected high-risk task adds two, one that corrects it and one that reviews it again. In a session only the reviewers count.
- A build run that is cut off resumes the same way, or from its ledger when the run id is lost or the session built it.
- A second brainstorm round can steer away from the earlier ideas (`avoid`), stay inside one theme (`focus`) or use angles of your own (`lenses`).

</details>

<details>
<summary><b>Scripts</b></summary>

<br>

`skills/research/scripts/vafer_check.py`

| Command | What it does |
|---|---|
| `fetch <run> <url>...` | Saves a text copy of each page under `pages/`. It handles charsets, tables and PDFs (with `pdftotext`), and flags empty, boilerplate or binary pages. |
| `check <run>` | Matches every cited number, date and quote against the receipts and page copies. It reads Turkish and English number formats, including words such as "4 bin 472", and recomputes equations. It flags uncited figures, claims backed only by lead-class sources, dangling or unused citations, and method words that leak into the report. |
| `diff <old> <new>` | Exits with an error if an edit lost, changed or added a number or quote, dropped a citation, or detached a citation from its sentence. |

`skills/research/scripts/vafer_assemble.py`, used by both research skills

| Command | What it does |
|---|---|
| `fetch <run> <url>...` | The same snapshots, downloaded in parallel with a 45-second limit per page. It reads PDFs through pypdf when `pdftotext` is missing, and saves a failed page as `.failed` so it is never read as a source. |
| `lint <run> <id>` | Runs the figure, quote and citation checks on one section draft. |
| `build <run>` | Merges `front.md`, the section drafts and `back.md` into `report.md` with one citation numbering and one sources list. `--complete` leaves out drafts that were cut off. It warns when the dispute table has more than 8 rows. `--share` writes a separate copy with local source paths withheld. |
| `evidence <run>` | Writes `evidence.md` (coverage and the conflict ledger) from the `Row:` and `Conflict:` lines of the notes. |
| `check <run>` | Runs the report check, answers the flags of claims already marked † and prints the flags still open, and any figure that is firm in the summary but hedged in the body. |

`skills/build/scripts/vafer_build.py`

| Command | What it does |
|---|---|
| `lint <plan>` | Checks plan format, spec coverage and complete signatures. The flag `ignored-file` names a file that `.gitignore` covers, since no commit would hold it. Paths may contain square brackets, as in `app/[slug]/page.tsx`, but no `*` or `?`. Prints the tasks in build order, `mode` (`session` for up to three tasks, `workflow` for more) and the expected agents and minutes. |
| `start <run> <plan> <repo>` | Refuses a dirty tree and a git without a known author, creates the run branch and skips tasks the ledger shows as passed. When a run was cut off, it goes on with the unfinished edits of the next task. For an unfinished correction it refuses and names the `brief` command that continues it. `--python "py -3"` sets the launcher that the briefs print. `--trailer "Co-Authored-By: Name <mail>"` puts that line at the end of every commit the gate makes, with or without `--message`. Repeat the option for more lines. A later `start` keeps the lines, or replaces them when it has the option. |
| `brief <run> implement --task T1` | Prints the instructions for one role, with the files, the test and the commands to run. The other roles are `brief <run> check --task T1` for a high-risk task, which can send it back to `implement` once, `brief <run> review` for the branch and `brief <run> fix` for the correction. |
| `gate <run> --tasks T1` | Tests a single task, reruns the test without the change and commits. A test that still passes is refused. Unrelated changes stop the gate. `left` names new files that the test or a hook left behind, now in `logs/T1-left/`. A successful replay returns the original commit. When another git process holds the index for more than five seconds, the gate refuses and counts no attempt. `gate <run> --tasks T1 --message "<text>"` sets the commit message for projects that want a fixed form. After a second failure the edits move to `logs/T1-parked.patch`, which `git apply` restores. |
| `gate <run> --blocked T1 --reason "<sentence>"` | Records an attempt that could not be tested, with its reason. It counts as a failed one. |
| `gate <run> --fix` | Tests and commits the correction after a review with open points, as `R1`. It has two attempts. After a first failure the edits stay, and `brief <run> fix` gives the reason and the log. `gate <run> --fix --exempt "<reason>"` is for a point that no test can notice; the next reviewer judges the reason. After a second failure the edits move to `logs/R1-parked.patch` and the files return to the last commit. `gate <run> --fix --blocked --reason "<sentence>"` ends the correction before that. |
| `doctor <run>` or `finish <run>` | Two names for one inventory: the current branch, `run_branch`, `from` (the branch the run left), worktrees, ignored directories, active changes and recorded events. All files stay in place. For a folder without a build, these two and `status` say that none was started there, with exit 2. |
| `package <run>` | Writes the branch diff and runs the suite. It lists the tasks whose test is proven, weak or exempt, and as `left` the files that the suite left behind. Each new package requires a fresh review of its HEAD. |
| `status <run>` | Recomputes the delivery verdict and writes `verify.json` and `card.md`, the summary to show or paste into a pull request. `rejected` holds what independent reviews found wrong in a task, `patches` names the saved edits of parked tasks, `left` the files that test runs left behind, `kept` the edits that a gate replaced, as git blobs, and `unrecorded` the commits on the branch that the gate did not make. Exit 0 for PASS, 1 for FAIL or INCOMPLETE, 2 on refusal. |

`skills/eval/scripts/vafer_eval.py`

| Command | What it does |
|---|---|
| `prep <spec> <run>` | Checks the spec, copies the frozen fixture into one folder per cell, assigns the arms by a seeded shuffle and writes each cell's `TASK.md`, `cells.json` and the `mark.py` helper. It prints the estimated agents, minutes and a rough token count. |
| `pairs <run>` | Pairs the valid cells of old and new by rep and makes two blind judge folders per pair and judge metric, one per order, with the hidden map in `judges.json`. |
| `score <run>` | Computes each metric per valid cell, runs an exact permutation test between old and new (a sign test for a judge metric), checks that the fixture is unchanged and writes `scores.json` and `eval.md` with the verdict: ADOPT, KEEP OLD, NOTHING TO FIX or TOO FEW. |

The scripts need only Python's standard library. pypdf is used for PDFs when it is installed.

</details>

<details>
<summary><b>Repository</b></summary>

<br>

```text
AGENTS.md                Codex routing guidance
CHANGELOG.md             what changed and how to upgrade
.agents/skills/          eleven Codex entry points
.claude-plugin/          plugin.json · marketplace.json
hooks/                   hooks.json · routing.md, the note the SessionStart hook prints
skills/
  research/              SKILL.md · references/ · scripts/vafer_check.py · scripts/vafer_assemble.py
  deep-research/         SKILL.md · workflows/deep-research.js
  brainstorm/            SKILL.md · workflows/brainstorm.js
  design/                SKILL.md · references/spec.md
  plan/                  SKILL.md · references/example.md
  build/                 SKILL.md · references/plan-format.md · references/workspace.md · briefs/ · workflows/build.js · scripts/vafer_build.py, the command, and its modules vafer_brief.py · vafer_card.py · vafer_delivery.py · vafer_fix.py · vafer_gate.py · vafer_lock.py · vafer_plan.py · vafer_proof.py · vafer_run.py
  debug/                 SKILL.md
  verify/                SKILL.md · scripts/vafer_verify.py · scripts/vafer_workspace.py
  review/                SKILL.md
  finish/                SKILL.md
  eval/                  SKILL.md · examples/ · workflows/eval.js · scripts/vafer_eval.py
tests/                   python -m unittest discover -s tests
evals/                   prompts that check which skill opens
docs/research/           the research behind the design
docs/history/            evaluation records
docs/artwork/            Three.js scene, animation and static cover
```

The tests run offline. The [skill-selection prompts](evals/README.md) are optional and paid. The workflow tests need Node, and the build tests need git. Version 0.0.3 of the research skill is at git tag `v0.0.3`; [why it was rebuilt](docs/history/v0.0.4-results.md#why-004-was-a-rebuild).

</details>

## License

VAFER is released by Deuz-AI under the [MIT License](LICENSE).

<br>

<div align="center">
<sub>vafer 0.10.0 · research 0.0.7 · deep-research 0.2.2 · brainstorm 0.2.2 · design 0.2.0 · plan 0.4.0 · build 0.4.0 · debug 0.2.0 · verify 0.3.0 · eval 0.3.2 · review 0.2.0 · finish 0.2.0</sub>
</div>
