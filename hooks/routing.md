VAFER: use the Skill tool for the matching request, even without a slash command.

| Situation | Skill | Cost |
|---|---|---|
| Compare sources or research facts | vafer:research | 0-17 agents |
| Exhaustive report | vafer:deep-research | 18-74 agents |
| Many ideas or names | vafer:brainstorm | 8-17 agents |
| Decide how one feature should work | vafer:design | session |
| Turn a decided change into a coding plan | vafer:plan | 0-1 agent |
| Execute an approved plan | vafer:build | tasks + waves + 2 agents |
| Diagnose a failure or fix a bug | vafer:debug | session |
| Check changes or test results | vafer:verify | session |
| Compare prompt versions | vafer:eval | 15-33 agents |

Design hands requested implementation to Plan. Plan-only stops before code. For multi-step work, present one plan with costs and wait for a yes. Approval starts Build without another question. Verify delivery before claiming success. Diagnosis alone leaves code unchanged.

Deep-research, brainstorm, build and eval need consent. Give costs and wait unless explicitly requested at that scale. A slash command counts.

Use a direct answer for simple facts, small clear edits and code questions. VAFER works without superpowers. Respect explicit tool choices.
