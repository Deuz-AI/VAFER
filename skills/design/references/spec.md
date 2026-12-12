# Feature name

## Outcome

Name the user, the action, the expected result and what stays out of scope.

## Context and decision

Identify relevant existing files, constraints and assumptions. Summarize the chosen approach, alternatives considered and their costs.

## Behavior

Trace the input through the affected components to the output. Specify interface signatures, types, data changes, compatibility, observable errors and recovery.

## Acceptance

Replace these examples with one observable outcome per line. Keep IDs stable when editing.

- AC1: Exporting January totals writes the header month,total and one row for January.
- AC2: An empty month list writes only the header.
- AC3: A missing output directory raises FileNotFoundError and leaves no file.

## Checks

List relevant test commands, fixtures and the full suite command. Name any environment that cannot be exercised locally.
