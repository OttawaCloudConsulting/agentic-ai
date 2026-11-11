"""Tests for check_narrative.py's repo-location handling.

Run: python3 -I -m unittest discover -s skills/narrative/tests
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "check_narrative.py"
CONFIG = SCRIPT.parent / "repo_config.json"

NARRATIVE = """# A finding as the title

**Date:** 2026-11-10
**Code changed:** none

## What happened

Prose.
"""


class NonInteractive(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.mkdtemp()
        d = Path(self.ws) / "DailyReports" / "narratives"
        d.mkdir(parents=True)
        self.file = d / "20261110-a-finding.md"
        self.file.write_text(NARRATIVE, encoding="utf-8")
        self.had_config = CONFIG.exists()

    def run_checker(self, *args):
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *args, str(self.file)],
                              cwd=self.ws, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=30)

    def test_no_terminal_never_prompts_and_saves_nothing(self):
        if self.had_config:
            self.skipTest("a repo_config.json already exists next to the script")
        r = self.run_checker()
        self.assertNotIn("Choose 1, 2 or 3", r.stdout)
        self.assertIn("assuming git repos are first-level sub-directories", r.stderr)
        self.assertIn(r.returncode, (0, 1))
        self.assertFalse(CONFIG.exists())

    def test_mode_flag_needs_no_config_and_no_prompt(self):
        r = self.run_checker("--mode", "root")
        self.assertNotIn("Choose 1, 2 or 3", r.stdout)
        self.assertNotIn("no terminal to ask", r.stderr)
        self.assertIn(r.returncode, (0, 1))

    def test_other_mode_requires_location(self):
        self.assertEqual(self.run_checker("--mode", "other").returncode, 2)
        self.assertIn(self.run_checker("--mode", "other", "--location", "repos").returncode, (0, 1))

    def test_unknown_mode_is_a_usage_error(self):
        self.assertEqual(self.run_checker("--mode", "nope").returncode, 2)


if __name__ == "__main__":
    unittest.main()
