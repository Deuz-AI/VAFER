"""The SessionStart hook: hooks.json, the routing note it prints, and the command itself in bash, sh and PowerShell.

The command is one line that both shell families read: `cat` is a PowerShell alias of Get-Content, and the stderr
target `${null:-/dev/null}` is /dev/null to sh but an unset variable, that is $null, to PowerShell. `exit 0` keeps a
missing file from ever reaching the user as an error.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]
HOOKS = REPOSITORY / "hooks" / "hooks.json"
ROUTING = REPOSITORY / "hooks" / "routing.md"
MAX_ROUTING_WORDS = 220
SKILL_NAMES = ("research", "deep-research", "brainstorm", "design", "plan", "build", "debug", "verify", "eval", "review", "finish")
EMPHATIC = re.compile(r"\b(MUST|NEVER|ALWAYS|IMPORTANT|CRITICAL|REQUIRED)\b")
PLACEHOLDER = "${CLAUDE_PLUGIN_ROOT}"


def session_start_commands() -> list[dict]:
    config = json.loads(HOOKS.read_text(encoding="utf-8"))
    return [hook for group in config["hooks"]["SessionStart"] for hook in group["hooks"]]


def posix_shell(name: str) -> str | None:
    """A real bash or sh; on Windows not the WSL launcher, which fails without a Linux distro."""
    path = shutil.which(name)
    if path and os.name == "nt" and re.search(r"\\(System32|Sysnative|WindowsApps)\\", path, re.I):
        return None
    return path


def lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").rstrip("\n").split("\n") if text.strip() else []


class HookConfigTests(unittest.TestCase):
    def test_bilingual_trigger_examples_match_one_advertised_skill(self):
        """Offline routing contract: each cue occurs in exactly one loaded route or description."""
        rows = dict((name, situation.lower()) for situation, name in re.findall(
            r"^\| ([^|]+) \| vafer:([\w-]+) \|", ROUTING.read_text(encoding="utf-8"), re.M))
        for name in SKILL_NAMES:
            skill = (REPOSITORY / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            rows[name] += " " + re.search(r"^description: (.+)$", skill, re.M)[1].lower()
        cases = {
            "design": [("CSV için nasıl yapalım, seçenekleri anlat", "nasıl yapalım"),
                       ("Help me compare options before writing a feature spec", "writing a feature spec")],
            "plan": [("Karar verdik, uygulama planı hazırla, henüz kod yazma", "uygulama planı"),
                     ("Write an implementation plan before any code", "implementation plan before any code")],
            "build": [("Onayladığım planı uygula", "planı uygula"),
                      ("Execute an approved plan in plan.md", "execute an approved plan")],
            "debug": [("Rapor neden bozuldu? Sadece açıkla", "neden bozuldu"),
                      ("Diagnose a failure in CSV export, leave files alone", "diagnose a failure")],
            "verify": [("Profil değişikliklerini doğrula ve testleri çalıştır", "testleri çalıştır"),
                       ("Run relevant tests for the profile helper", "run relevant tests")],
        }
        for name, examples in cases.items():
            for prompt, cue in examples:
                with self.subTest(prompt=prompt):
                    self.assertIn(cue, prompt.lower())
                    self.assertEqual([k for k, row in rows.items() if cue in row], [name])

    def test_hooks_json_has_one_session_start_command(self):
        config = json.loads(HOOKS.read_text(encoding="utf-8"))
        self.assertEqual(set(config["hooks"]), {"SessionStart"})
        self.assertEqual(config["hooks"]["SessionStart"][0]["matcher"], "startup|clear|compact")  # not resume: replayed
        [hook] = session_start_commands()
        self.assertEqual(hook["type"], "command")
        self.assertNotIn("shell", hook)  # bash or sh where present, PowerShell on Windows without Git Bash
        self.assertNotIn("args", hook)

    def test_command_names_files_that_exist(self):
        command = session_start_commands()[0]["command"]
        named = re.findall(r'"\$\{CLAUDE_PLUGIN_ROOT\}/([^"]+)"', command)  # quoted, as plugin validate asks
        self.assertEqual(named, ["hooks/routing.md"])
        for rel in named:
            self.assertTrue((REPOSITORY / rel).is_file(), rel)
        for word in ("python", "node", "py "):
            self.assertNotIn(word, command)

    def test_routing_note_budget_and_language(self):
        text = ROUTING.read_text(encoding="utf-8")
        self.assertLessEqual(len(text.split()), MAX_ROUTING_WORDS)
        self.assertTrue(text.isascii())  # Windows PowerShell 5.1 would mangle UTF-8 on the way out
        self.assertEqual(EMPHATIC.findall(text), [])
        for name in SKILL_NAMES:
            self.assertRegex(text, rf"\| vafer:{name} \|", name)  # one table row per skill
        self.assertIn("| vafer:build | 0-1 agent up to 3 tasks, else 1/task + 2; high-risk +1 |", text)
        for part in ("Skill tool", "wait", "yes", "superpowers", "direct answer"):
            self.assertIn(part, text)


class HookCommandTests(unittest.TestCase):
    """Runs the command as Claude Code would: the placeholder exported, and rewritten to ${env:...} for PowerShell."""

    def setUp(self):
        self.command = session_start_commands()[0]["command"]
        self.expected = lines(ROUTING.read_text(encoding="utf-8"))
        self.empty = Path(tempfile.mkdtemp(prefix="vafer-hook-"))
        self.addCleanup(shutil.rmtree, self.empty, ignore_errors=True)

    def run_in(self, argv: list[str], root: Path, posix: bool) -> subprocess.CompletedProcess:
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": root.as_posix() if posix else str(root)}
        return subprocess.run(argv, capture_output=True, env=env, timeout=60)

    def check(self, argv_for, posix: bool):
        printed = self.run_in(argv_for(), REPOSITORY, posix)
        self.assertEqual((printed.returncode, printed.stderr), (0, b""))
        self.assertEqual(lines(printed.stdout.decode("ascii")), self.expected)
        missing = self.run_in(argv_for(), self.empty, posix)
        self.assertEqual((missing.returncode, missing.stdout, missing.stderr), (0, b"", b""))

    def test_posix_shells_print_the_note(self):
        shells = [s for s in (posix_shell("bash"), posix_shell("sh")) if s]
        if not shells:
            self.skipTest("no bash or sh")
        for shell in shells:
            with self.subTest(shell=shell):
                self.check(lambda: [shell, "-c", self.command], posix=True)

    def test_powershell_prints_the_note(self):
        shells = [s for s in (shutil.which("powershell"), shutil.which("pwsh")) if s]
        if not shells:
            self.skipTest("no PowerShell")
        script = self.command.replace(PLACEHOLDER, "${env:CLAUDE_PLUGIN_ROOT}")
        for shell in shells:
            with self.subTest(shell=shell):
                self.check(lambda: [shell, "-NoProfile", "-NonInteractive", "-Command", script], posix=False)


if __name__ == "__main__":
    unittest.main()
