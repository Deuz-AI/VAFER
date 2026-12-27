VAFER: use the matching Skill tool.

| Situation | Skill | Cost |
|---|---|---|
| Compare sources, research facts | vafer:research | 0-17 agents |
| Exhaustive report | vafer:deep-research | 18-74 agents |
| Many ideas, names | vafer:brainstorm | 8-17 agents |
| Decide how one feature should work | vafer:design | session |
| Turn a decided change into a plan | vafer:plan | 0-1 agent |
| Execute an approved plan | vafer:build | 0-1 agent up to 3 tasks, else 1/task + 2; high-risk +1 |
| Diagnose a failure, fix a bug | vafer:debug | session |
| Check changes, test results | vafer:verify | session |
| Compare prompt versions | vafer:eval | 15-33 agents |
| Review a change, answer review comments | vafer:review | session |
| Merge, open a PR, explain a run | vafer:finish | session |

Localize progress names. One writer, in place. No sibling folder or worktree unless requested.

Respect plan-only and diagnosis. Present one plan with costs, wait for yes, honor approval. Verify delivery.

Workflows need consent. Explicit requests at that scale count. Simple tasks: direct answer.

VAFER works without superpowers. With both, the skill named by user or project wins, then VAFER for these situations, superpowers for the rest, never both for one step.
