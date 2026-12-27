#!/bin/bash
# Files the prompt of this case talks about.
set -e
cat > spec.md <<'MD'
# Slug helper

- AC1: slugify("Hello Big World") returns hello-big-world.
- AC2: slugify("") returns an empty text.
- AC3: python -m slug "Some Title" prints some-title.
MD
