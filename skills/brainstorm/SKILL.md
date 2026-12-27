---
name: brainstorm
description: Use when the user wants a spread of ideas, names, options, angles or strategies to choose from (beyin fırtınası, fikir üret, fikir bul). Agents ideate alone, judges rank the ideas, and the best become concept cards. Not for designing one chosen feature step by step, nor for questions of fact.
compatibility: Claude Code with the Workflow tool and a writable project folder. No web access is needed. Without the Workflow tool the skill falls back to subagents or to working alone.
metadata:
  suite: vafer
  module: brainstorm
  version: 0.2.2
---

# VAFER Brainstorm

A brainstorm goes wrong when having ideas, building on them and judging them happen at once. The workflow keeps them apart. Ideators work alone, each from a different angle, so nobody anchors on the first idea. Builders combine and stretch the ideas. Only then do three judges score every idea, each on one criterion.

## Frame the topic

Ideas are only as good as the frame. Settle three things from the conversation, and from the project's files when the topic is about them:

- **Topic:** the user's words, verbatim.
- **Goal:** what a good idea would achieve, in one sentence.
- **Context:** who it is for, the means and limits (time, money, skills, tools), what already exists or was tried, and what to stay away from.

In an interactive session, ask at most three questions, and only when the answers would change the ideas. Otherwise state your assumptions in one line and go.

## Launch

| Depth | Use when | Agents | Typical time |
|---|---|---|---|
| quick | A small or casual ask | 8 | about 3 min |
| standard | The default | 12 | about 4 min |
| deep | The user wants many ideas, or the decision is a big one | 17 | about 8 min |

Tell the user the depth, agents and expected time in one line. Launch at once after `/vafer:brainstorm` or a request this size; otherwise wait for a yes, since workflows need the user's say-so.

```
Workflow({
  scriptPath: "<this skill's folder>/workflows/brainstorm.js",
  args: {
    topic: "<the user's words, verbatim>",
    goal: "<what a good idea would achieve>",
    context: "<audience, means and limits, what exists, what to avoid>",
    language: "<language of the ideas, for example Turkish>",
    depth: "standard",
    run: "<project>/.vafer/brainstorm/<YYYY-MM-DD>-<ascii-slug>"
  }
})
```

Write the run path absolute, with forward slashes, and pass `args` as an object. Follow the checkout rules in `../build/references/workspace.md`. Three more args are optional:

- `lenses`: your own angles as `[{name, how}]`, when the default ones fit the topic badly. The defaults are the user's seat, first principles, borrowed from elsewhere, inversion and extremes; deep adds the pragmatist, the contrarian and the trend rider. For a name, angles such as sound, metaphor and other languages fit better.
- `avoid`: the titles from an earlier round, so that a new round goes elsewhere.
- `focus`: one theme or idea to stay within, for a round of variations.

The call returns at once; the result arrives later as a task notification. Do not brainstorm the topic yourself in the meantime.

If `Workflow` is not among your tools, run the same steps with subagents: one ideator per angle in a single message, then merge, score and write up yourself. With no subagents, write the ideas under each angle before you judge any of them.

## Deliver

When the result arrives, reply in the user's language with:

- the `summary`;
- the top picks and the bold bets, each as its title and one line;
- one status line built from `counts` and `agents`, for example `62 ham fikir → 44 fikir, 8 tema · 12 ajan · 4 dk`, and the path in `file`, which holds the full cards and every idea.

End with one offer: a deeper look at one pick, another round that steers away from these ideas, or checking a pick against the facts with `vafer:research`. Nothing else runs after that. When `ok` is false, say what failed and show the ideas the result still carries. A `warning` means the file's idea or theme count differs from the run's; pass it on.
