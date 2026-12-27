---
name: design
description: Use when deciding how a chosen feature should work, comparing architecture options or writing a feature spec (özellik tasarla, nasıl yapalım, mimari seç). Many ideas belong to vafer:brainstorm. A decided change goes to vafer:plan.
compatibility: A session with project file access. No workflow, network or subagents required.
metadata:
  suite: vafer
  module: design
  version: 0.1.0
---

# VAFER Design

Turn one idea into a testable agreement. Work in this session, in the user's language. A request for a list of ideas belongs to `vafer:brainstorm`. For an already specified change, go straight to `vafer:plan` if planning is requested. Answer a small, unambiguous edit directly.

## Understand the change

1. Read project instructions, related files, public interfaces, existing tests and the nearest example. Trace the current flow from the user action to the stored or displayed result.
2. State who needs what and how to recognize success. Distinguish observations from assumptions. Ask only questions whose answers would change behavior, scope, compatibility or cost. Resolve questions the repository answers yourself.
3. If genuine alternatives exist, compare up to three on the same constraints. Give the benefit, cost and failure mode of each and recommend one. Resolve consequential open choices with the user before handing off.

## Write the spec

Use `references/spec.md` as the template. Work in the current checkout, as `../build/references/workspace.md` describes. Save a fresh `<repo>/.vafer/build/<YYYY-MM-DD>-<ascii-slug>/spec.md`. Reuse the current run when refining its draft. Keep existing user specs intact. Include exact observable results, data flow, interfaces and failures. Give each acceptance criterion a unique stable ID such as `AC1` on a single line. Keep the spec proportional to the change.

## Hand off

Show the decision, tradeoffs, assumptions, acceptance criteria and spec path. For design alone, stop. When planning or implementation was requested, pass the spec and the same run folder to `vafer:plan`. Preserve a plan-only request. The single implementation approval comes after the plan with its cost estimate. Write no production code and start no Build here.
