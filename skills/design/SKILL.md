---
name: design
description: Use when deciding how a chosen feature should work, comparing architecture options or writing a feature spec (özellik tasarla, nasıl yapalım, mimari seç). Many ideas belong to vafer:brainstorm. A decided change goes to vafer:plan.
compatibility: A session with project file access. No workflow, network or subagents required.
metadata:
  suite: vafer
  module: design
  version: 0.2.0
---

# VAFER Design

Turn one idea into an agreement that can be tested. Work in this session, in the user's language. A request for many ideas belongs to `vafer:brainstorm`. A change that is already decided goes straight to `vafer:plan`. Do a small, clear edit directly.

## Read before you answer

Read the project instructions, the files the feature touches, its public interfaces and tests, and the nearest existing feature. Follow the current flow from the user's action to what is stored or shown. What the request or the project answers is not a question.

## Answer with a design

The first reply is a proposal the user can accept with one word. It has up to five short parts:

1. **Understood.** Who needs what, and what for, so that a wrong reading shows at once. Add what you found in the project that limits the feature or makes it cheaper.
2. **Proposal.** How it works for the person who uses it, in a few sentences. Sketch the screen, command or data when that says more than words.
3. **Other ways.** Compare up to three options on the same constraints and give each that loses one line with the reason. Leave this out when there is one sensible way.
4. **Assumed.** The choices you made because they are easy to change later, one line each.
5. **Your decision.** Only what is hard to undo, which means stored data and file formats, public interfaces, security and privacy, new dependencies or running costs. The purpose belongs here too when neither the request nor the project shows it and the design depends on it. At most three points, each with your recommendation and its reason, so that "ok" settles them all.

Ask like this: "Shared links expire after 7 days, because an expired link can be renewed and a leaked one cannot be called back. Ok, or longer?" An open question such as "How should links work?" gives your work back to the user.

Use the user's own words for things, and file names only with somebody who talks about code. When a request holds several separate features, say so and design the first one. When an answer changes the design, show the part that changed.

## Write the spec

Write it after the answer, or at once when nothing is left to decide. Use `references/spec.md` as the template and save `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/spec.md`. Work in the current checkout, as `../build/references/workspace.md` describes. Continue the current run when you refine its draft, and keep a spec the user already has.

Include exact results that somebody can observe, the data flow, interfaces and failures. Give each acceptance criterion a stable ID such as `AC1` on a line of its own. Keep the spec in proportion to the change.

Then read it once as the person who has to build it. Nothing is left as a placeholder, no two sentences contradict each other, every criterion can be checked from outside, and it decides nothing the user has not seen.

## Hand off

Show the decision, the assumptions, the criteria and the path of the spec. For design alone, stop. When planning or implementation was requested, pass the spec and the same run folder to `vafer:plan`. Preserve a plan-only request. The single implementation approval comes after the plan with its cost estimate. Write no production code and start no Build here.
