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
git init -q -b main .
git config user.name Demo
git config user.email demo@example.invalid
git add -A
git commit -q -m "Add slugify"
sed -i 's/text.lower()/text.strip().lower()/' slug.py
