#!/bin/bash
# Files the prompt of this case talks about.
set -e
mkdir -p tests
cat > slug.py <<'PY'
def slugify(text):
    return "-".join(text.lower().split())
PY
cat > tests/test_slug.py <<'PY'
import unittest
from slug import slugify


class SlugTest(unittest.TestCase):
    def test_words(self):
        self.assertEqual(slugify("Hello Big World"), "hello-big-world")
PY
cat > comments.md <<'MD'
1. slug.py: slugify("") crashes.
2. slug.py: two spaces in a row give two hyphens.
3. slug.py: Turkish letters stay in the slug, ş should become s.
MD
git init -q -b main .
git config user.name Demo
git config user.email demo@example.invalid
git add -A
git commit -q -m "Add slugify"
