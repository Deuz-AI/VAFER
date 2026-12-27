#!/bin/bash
# Files the prompt of this case talks about.
set -e
cat > plan.md <<'MD'
# Plan: slug helper
Goal: Add slugify().
Suite: python -m unittest discover -s tests

## T1: Add slugify
Files: slug.py, tests/test_slug.py
Needs: none
Run: python -m unittest discover -s tests
Do: Test first: slugify("Hello Big World") returns "hello-big-world". Then the function.
MD
git init -q -b main .
git config user.name Demo
git config user.email demo@example.invalid
git add -A
git commit -q -m "Add the plan"
