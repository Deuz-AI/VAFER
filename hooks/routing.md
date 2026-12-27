VAFER: use the matching Skill tool.

| Situation | Skill | Cost |
|---|---|---|
| Compare sources or research facts | vafer:research | 0-17 agents |
| Exhaustive report | vafer:deep-research | 18-74 agents |
| Many ideas or names | vafer:brainstorm | 8-17 agents |
| Decide how one feature should work | vafer:design | session |
| Turn a decided change into a coding plan | vafer:plan | 0-1 agent |
| Execute an approved plan | vafer:build | 0-1 agent up to 3 tasks, then 1/task + 2 |
| Diagnose a failure or fix a bug | vafer:debug | session |
| Check changes or test results | vafer:verify | session |
| Compare prompt versions | vafer:eval | 15-33 agents |
| Choose a working directory | vafer:workspace | session |
| Review a change | vafer:review | session |
| Explain a run | vafer:doctor | session |
| Close out a run | vafer:finish | session |

Localize progress names. Work in place. No sibling folder or extra worktree unless requested. One writer per checkout.

Respect plan-only and diagnosis. Present one plan with costs and wait for yes. Honor existing approval. Verify delivery.

Workflows need consent. Explicit requests at that scale count. Use a direct answer for simple tasks. VAFER works without superpowers.
