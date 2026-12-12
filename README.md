<div align="center">

# VAFER

**Agent skills for research you can check and ideas you can use.**

Claude Code · Codex

</div>

<br>

| Skill | You type | You get |
|---|---|---|
| [**vafer:research**](skills/research/SKILL.md) | `/vafer:research <question>` | A cited report. A script checks every number, date and quote against a saved copy of its page. |
| [**vafer:deep-research**](skills/deep-research/SKILL.md) | `/vafer:deep-research <question>` | The same method as one workflow of 18 agents. A long report with 2.8 to 4.5 times the verified facts of built-in deep research. |
| [**vafer:brainstorm**](skills/brainstorm/SKILL.md) | `/vafer:brainstorm <topic>` | 12 agents brainstorm. About 60 raw ideas become ranked concept cards in four minutes. |
| [**vafer:build**](skills/build/SKILL.md) | `/vafer:build <plan>` | A written plan built in parallel waves on its own branch. A script commits each task only when its test command passes. |
| [**vafer:eval**](skills/eval/SKILL.md) | `/vafer:eval <brief change>` | The old brief, the new one and a control run several times each on frozen inputs. A script scores the outputs, blind judges compare old and new in both orders, and a verdict comes with a cost estimate before launch. |

```text
> /vafer:deep-research AB Yapay Zekâ Yasası (AI Act): yükümlülükler, yürürlük takvimi, cezalar …

  AB Yapay Zekâ Yasası (Tüzük (AB) 2024/1689) yapay zekâ sistemlerini risk düzeyine
  göre düzenler ve 1 Ağustos 2024'te yürürlüğe girdi. …

  Kapsam 34/34 satır · Rakam kontrolü 492/498 eşleşti, 12 uyarının hepsi yanıtlandı
  · 77 kaynak · 10 ajan · 15 dk
  .vafer/research/2026-11-10-ab-ai-act/report.md
```

## Install

VAFER is a Claude Code plugin. In Claude Code, add this repository as a marketplace and install the plugin:

```text
/plugin marketplace add Deuz-AI/VAFER
/plugin install vafer@deuz-ai
```

A local clone works too: `/plugin marketplace add <path to the clone>`. The five skills then show up as `vafer:research`, `vafer:deep-research`, `vafer:brainstorm`, `vafer:build` and `vafer:eval`.

| Skill | Host | Needs |
|---|---|---|
| vafer:research | Claude Code, Codex | A web search tool. Subagents, Python 3 and a writable folder make it faster and let the script check the report. |
| vafer:deep-research | Claude Code | The Workflow tool, web search and Python 3. It uses the scripts of vafer:research, which comes in the same plugin. |
| vafer:brainstorm | Claude Code | The Workflow tool. |
| vafer:build | Claude Code | The Workflow tool, git, Python 3, and a git repository with a clean working tree. |
| vafer:eval | Claude Code | The Workflow tool and Python 3. |

On Codex, copy `skills/research` into `.agents/skills/`, call it with `$research`, and start Codex with `--search` for live results. On Claude Code, a `deny` rule for WebSearch or WebFetch in `settings.json` blocks all research.

## Automatic use

A SessionStart hook (`hooks/hooks.json`) prints `hooks/routing.md` into Claude's context when a session starts, is cleared or is compacted. It is a 200-word note: which situation fits which skill and what it costs, when to answer directly instead, and how VAFER shares the work with superpowers. The hook is one `cat` line that runs in bash, sh and PowerShell, needs no Python or Node, and prints nothing when the file is missing.

Claude can then load a skill without being named. The four workflow skills still ask first when Claude chose them: it frames the task, gives the one-line cost notice and waits for a yes. A typed slash command, or a request for a run that size, launches at once.

To turn it off, delete `hooks/hooks.json` from the installed plugin folder, or set `"disableAllHooks": true` in `settings.json`, which stops every hook. Typed slash commands keep working.

## How they work

```text
vafer:research        plan → researchers → settle conflicts → gap wave → one editor per section → script builds the report → check
vafer:deep-research   plan → 8 researchers at once, each with an editor → script builds the report and evidence → writer → check
vafer:brainstorm      frame → 5 ideators alone → 2 builders → curator groups → 3 judges → script ranks → concept cards
vafer:build           lint the plan → implementers per wave → script runs each test and commits → fixer → reviewer
vafer:eval            prep the cells → one agent per cell, all at once → blind judges in both orders → script scores → verdict
```

Each editor's rewrite is kept only if `vafer_check.py diff` finds no lost number, quote or citation.

The two research skills rest on three ideas:

- **Receipts.** Researchers save a text copy of every page they cite and quote the exact words behind each fact.
- **A script checks the report.** It matches every cited number, date and quote against those copies and recomputes equations. The check is code, not a model grading its own work.
- **A source ladder.** The primary record comes first, then official text, scholarly work and press. Encyclopedias only point to better sources. Where sources disagree, the ladder decides and the report shows the dispute.

The brainstorm skill keeps apart three steps that spoil each other when they are mixed: having ideas, building on them, and judging them.

The build skill lets no agent decide that a task is done: the script, its ledger and git do, and a cut-off run resumes from the ledger.

The eval skill lets no model grade a single output: the script counts what each cell wrote, and an exact permutation test decides whether the new brief beats the old one. Where no count can answer, judges compare old and new blind, once in each order, and a pair counts only when both orders agree.

## Results

These results were measured on the earlier versions: vafer-research 0.0.4, vafer-deep-research 0.1.0 and vafer-brainstorm 0.1.0.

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

**vafer:brainstorm**, one trial on Claude Opus 5.5: 62 raw ideas became 44 ideas in 8 themes, with 5 top picks and 2 bold bets, in 4.2 minutes for $2.73. It has not been compared with a single-agent brainstorm.

The samples are small: one run per arm, and the judges are models. In the deep-research comparison no checked fact was wrong in either arm; the one unsupported fact could not be verified either way. The full records are [vafer-research 0.0.4](docs/history/v0.0.4-results.md) and [vafer-deep-research 0.1.0](docs/history/vafer-deep-research-evaluation.md).

**vafer:eval**, live runs on 2026-12-04 and 2026-12-05: on judge-ties 15 of 15 cells were valid and the new judge brief lowered the share of the most common score from 0.352 to 0.283 (p 0.012), with 881k tokens in 23 seconds; version 0.2 printed NOTHING TO FIX for this run because its control gate was too coarse, and the 0.3 rule gives ADOPT on the same cells. On editor-readability, without the editor's own diff step, 4 of 5 edits detached a citation from its sentence and the verdict was KEEP OLD. With the diff step and 8 reps, all 8 edits kept every fact and blind judges preferred the edited section in 8 of 8 pairs, in both orders, with no inconsistent pair (p 0.004): verdict ADOPT, 16 of 16 cells valid, 1,943k tokens in 68 seconds against prep's estimate of 1,980k.

## More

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
| vafer:build | any plan | One implementer per task, one gate per wave, a starter and a reviewer | tasks + waves + 2 | about 5 min per wave, plus 5 |
| vafer:eval | 3 arms × 5 runs | One agent per cell, all in one wave, and a retry for a failed cell | 15, at most 24 | about 1 min at low effort (measured), 2 at medium and 4 at high (guesses) |
| | 2 arms × 8 runs, one judge metric | Then a runner for the pairs step and one judge per pair and order | 33 | about 3 min at low effort with medium judges (measured: 68 s) |

The times and the vafer:eval agent counts are estimates for the current versions; prep prints them, with a rough token figure, before each run. On the earlier versions, vafer:research Standard took 22 min, vafer:deep-research standard 16 to 19 min and vafer:brainstorm standard 4 min.

- A deep research run that is cut off is relaunched with `resumeFromRunId`, and finished agents come from the cache. When the run id is lost, `finish: true` builds the report from the drafts on disk.
- A build run that is cut off resumes the same way, or from its ledger when the run id is lost.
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
| `build <run>` | Merges `front.md`, the section drafts and `back.md` into `report.md` with one citation numbering and one sources list. `--complete` leaves out drafts that were cut off. It warns when the dispute table has more than 8 rows. |
| `evidence <run>` | Writes `evidence.md` (coverage and the conflict ledger) from the `Row:` and `Conflict:` lines of the notes. |
| `check <run>` | Runs the report check, answers the flags of claims already marked † and prints the flags still open, and any figure that is firm in the summary but hedged in the body. |

`skills/build/scripts/vafer_build.py`

| Command | What it does |
|---|---|
| `lint <plan>` | Checks the plan format, orders the tasks into waves and estimates agents and minutes. |
| `start <run> <plan> <repo>` | Refuses a dirty tree, creates the run branch and skips tasks the ledger shows as passed. |
| `gate <run> --tasks T1,T2` | Runs each task's test command and commits its declared files only on exit 0. It records the result in `ledger.jsonl` and reports stray files. |
| `package <run>` | Writes the branch diff and runs the suite. |
| `status <run>` | Rebuilds the counts from the ledger and git, drops review findings outside the diff and prints one line. |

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
.claude-plugin/          plugin.json · marketplace.json
hooks/                   hooks.json · routing.md, the note the SessionStart hook prints
skills/
  research/              SKILL.md · references/ · scripts/vafer_check.py · scripts/vafer_assemble.py
  deep-research/         SKILL.md · workflows/deep-research.js
  brainstorm/            SKILL.md · workflows/brainstorm.js
  build/                 SKILL.md · references/plan-format.md · workflows/build.js · scripts/vafer_build.py
  eval/                  SKILL.md · examples/ · workflows/eval.js · scripts/vafer_eval.py
tests/                   python -m unittest discover -s tests
docs/research/           the research behind the design
docs/history/            evaluation records
```

The tests run offline. The four workflow tests need Node, and the build tests need git. Version 0.0.3 of the research skill is at git tag `v0.0.3`; [why it was rebuilt](docs/history/v0.0.4-results.md#why-004-was-a-rebuild).

</details>

<br>

<div align="center">
<sub>vafer 0.6.0: research 0.0.6 · deep-research 0.2.1 · brainstorm 0.2.1 · build 0.1.1 · eval 0.3.1</sub>
</div>
