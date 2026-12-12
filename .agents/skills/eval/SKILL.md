---
name: eval
description: Prepare or score a controlled prompt comparison on frozen inputs (prompt A/B, skill testi). Live runs need isolated workers.
---

# VAFER Eval for Codex

Read [Eval](../../../skills/eval/SKILL.md) for the experiment format, scripts and verdicts. Use its [Python CLI](../../../skills/eval/scripts/vafer_eval.py) in Codex instead of launching Claude Workflow.

For a new experiment, run prep in a fresh folder and show the estimate. For existing results, use pairs or score as requested. Without authorized independent workers, stop a new experiment after prep, describe what remains and never simulate blind judgments.

For an authorized live experiment with isolated workers, assign each cell to one fresh worker. Give only its folder, the web policy and the commands `python "<run>/mark.py" <id> start` and `python "<run>/mark.py" <id> end`. Follow the printed task between those commands. Retry a failed cell once. For judge metrics run pairs and repeat with fresh workers for each judge folder. Keep assignment maps private from workers. Score using the Python script and report flags, lost cells, actual execution mode and verdict. Do not apply changes without approval.
