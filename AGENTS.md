# Using VAFER in Codex

When the user asks to use VAFER ("VAFER'i kullan", "vaferi kullan", "use VAFER"), choose the skill from the requested outcome and the active conversation. A named skill takes precedence. If the goal is still unclear, ask what they want to accomplish. A question about VAFER itself needs only an answer.

Read the matching `.agents/skills/<name>/SKILL.md` and follow its links to the source instructions. Tell the user which skill you chose. There is no need to ask them for a command.

| Goal | Skill |
|---|---|
| Answer a question with sources | vafer:research |
| Produce an exhaustive research report | vafer:deep-research |
| Generate and rank ideas | vafer:brainstorm |
| Decide how a chosen feature should work | vafer:design |
| Break a decided change into coding tasks | vafer:plan |
| Implement an approved plan | vafer:build |
| Diagnose or fix a failure | vafer:debug |
| Run tests or check delivery evidence | vafer:verify |
| Compare prompt versions experimentally | vafer:eval |
| Review a change or answer review comments | vafer:review |
| Merge, open a pull request, see what is left or explain a run | vafer:finish |

With superpowers installed too, a skill that the user or the project names wins. Otherwise VAFER applies to the goals in the table and superpowers to the rest. Never use both for one step.

Work in the current checkout. No sibling directory, clone or extra worktree unless explicitly requested. Follow [the workspace rules](skills/build/references/workspace.md) before writes. Keep one writer per checkout. Independent reads can run in parallel. Leave user files and local settings in place. For multi-step work introduce the workflow in the user's language with a short goal, then use descriptive task names. Example in Turkish: `Plandan Teslime · CSV dışa aktarımı`, then `T1 · Başlık satırını doğrula`. Preserve command names.

Keep simple, clear edits direct. For multi-step implementation, resolve open design choices, present the plan for one approval, then build and verify. Honor an existing explicit approval. Stop at the requested stage for design, planning or diagnosis alone. Mentioning VAFER by itself grants no approval to build or launch costly runs.
