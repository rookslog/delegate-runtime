"""Harness-skills installer: stamped deploy + drift check (install.py)."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "install.py"


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ENTRY), "codex", "--root", str(self.root), *args],
            capture_output=True, text=True, check=False,
        )

    def test_install_deploys_both_skills_with_manifest_and_ledger(self) -> None:
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        skills = self.root / "skills"
        self.assertTrue((skills / "delegate-to-antigravity" / "SKILL.md").is_file())
        self.assertTrue((skills / "delegate-to-claude" / "SKILL.md").is_file())
        self.assertTrue(
            (skills / "delegate-to-antigravity" / "schemas"
             / "delegate-result.schema.json").is_file()
        )
        self.assertFalse(list(skills.rglob("__pycache__")))
        manifest = json.loads(
            (skills / "delegate-runtime-skills-manifest.json").read_text()
        )
        self.assertIn("delegate-to-claude/SKILL.md", manifest["files"])
        ledger = (skills / "delegate-runtime-skills-maintenance.jsonl").read_text()
        self.assertEqual(len(ledger.strip().splitlines()), 1)

    def test_check_is_clean_after_install_and_catches_drift(self) -> None:
        self.run_cli()
        clean = self.run_cli("--check")
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        drifted = self.root / "skills" / "delegate-to-antigravity" / "SKILL.md"
        drifted.write_text("hand-edited\n", encoding="utf-8")
        dirty = self.run_cli("--check")
        self.assertEqual(dirty.returncode, 1)
        self.assertIn("BEHIND", dirty.stdout)

    def test_check_reports_extras_without_failing_on_them(self) -> None:
        self.run_cli()
        extra = self.root / "skills" / "delegate-to-claude" / "local-note.md"
        extra.write_text("operator-local\n", encoding="utf-8")
        result = self.run_cli("--check")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("EXTRA", result.stdout)

    def test_check_without_install_fails_loudly(self) -> None:
        result = self.run_cli("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("manifest", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
