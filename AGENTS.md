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

Keep simple, clear edits direct. For multi-step implementation, resolve open design choices, present the plan for one approval, then build and verify. Honor an existing explicit approval. Stop at the requested stage for design, planning or diagnosis alone. Mentioning VAFER by itself grants no approval to build or launch costly runs.
