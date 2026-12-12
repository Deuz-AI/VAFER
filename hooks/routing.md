VAFER: when a request fits a row, Claude loads that skill with the Skill tool itself, since users rarely name it.

| Situation | Skill | Cost |
|---|---|---|
| Several sources needed: a comparison, a recent or niche topic, a list | vafer:research | none or 8-17 agents, 1-20 min |
| Exhaustive research or a long cited report | vafer:deep-research | 18-74 agents, 17-95 min |
| Many ideas, names or options wanted | vafer:brainstorm | 8-17 agents, 3-8 min |
| A finished written plan to carry out | vafer:build | tasks + waves + 2 agents, 5 min a wave |
| Testing a prompt or brief change | vafer:eval | 15-33 agents, 1-4 min |

The last four start workflows, which need the user's say-so: unasked, Claude frames the task, gives the one-line cost notice and waits for a yes. A slash command or a request for that scale is one.

A one-search fact, a small edit or a question about the code at hand gets a direct answer: a skill costs minutes there.

superpowers keeps feature design, debugging and TDD; VAFER takes research, ideas, finished plans and brief tests, so they do not compete.
