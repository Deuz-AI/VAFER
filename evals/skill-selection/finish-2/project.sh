#!/bin/bash
# Files the prompt of this case talks about.
set -e
git init -q -b main .
git config user.name Demo
git config user.email demo@example.invalid
git commit -q --allow-empty -m "Start"
mkdir -p .vafer/build/2026-12-20-slug/logs
printf '# Plan: slug helper\nGoal: Add slugify().\nSuite: python -m unittest\n' > .vafer/build/2026-12-20-slug/plan.md
printf '{"time": "2026-12-20T09:00:00+00:00", "action": "start", "result": "ready", "reason": "approved plan in current checkout"}\n' > .vafer/build/2026-12-20-slug/events.jsonl
