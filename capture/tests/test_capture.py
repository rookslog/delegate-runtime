"""P2 capture surface: hook-written intents/outcomes + feedback close (SPEC.md)."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "capture" / "hooks"))
sys.path.insert(0, str(ROOT / "capture"))
sys.path.insert(0, str(ROOT / "intent-writer" / "scripts"))

import feedback
import spawn_capture
from intent_writer import read_records, rollup, store_files


def payload(**overrides) -> dict[str, object]:
    base: dict[str, object] = {
        "tool_name": "Agent",
        "tool_use_id": "toolu_abc123",
        "session_id": "sess-1",
        "tool_input": {"subagent_type": "no-such-pin-type", "model": "terra",
                       "prompt": "count the widgets"},
        "tool_response": {
            "agentType": "no-such-pin-type",
            "resolvedModel": "gpt-5.6-terra",
            "usage": {"input_tokens": 100, "output_tokens": 50},
        },
    }
    base.update(overrides)
    return base


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name) / "v2"
        os.environ["DELEGATE_CAPTURE_HOME"] = str(self.home)

    def tearDown(self) -> None:
        os.environ.pop("DELEGATE_CAPTURE_HOME", None)
        self.temp.cleanup()

    def run_hook(self, data: dict[str, object]) -> int:
        with unittest.mock.patch.object(sys, "stdin", io.StringIO(json.dumps(data))):
            return spawn_capture.main()

    def records(self):
        return read_records(store_files(self.home))

    def test_spawn_writes_intent_and_nonterminal_outcome(self):
        self.assertEqual(self.run_hook(payload()), 0)
        records = self.records()
        self.assertEqual([r["kind"] for r in records], ["intent", "outcome"])
        intent, outcome = records
        self.assertEqual(intent["run_id"], "toolu_abc123")
        self.assertEqual(intent["task_class"], {"class": None, "class_free": "no-such-pin-type"})
        self.assertEqual(intent["requested_model"]["id"], "openai:gpt-5.6-terra")
        self.assertEqual(intent["requested_effort"], "session-inherited")
        self.assertEqual(intent["surface"], "generic")  # type resolves to no pin file
        self.assertEqual(intent["harness_contract"]["label"], "generic-prompt")
        self.assertEqual(outcome["disposition"], "completed-unknown")
        self.assertFalse(outcome["terminal"])  # spec: hook never spends the terminal slot
        self.assertEqual(outcome["observed_model"]["identity_source"], "api")
        self.assertEqual(outcome["tokens"]["in"], 100)

    def test_no_resolved_model_means_intent_only(self):
        data = payload()
        data["tool_response"] = {"agentType": "x"}
        self.run_hook(data)
        self.assertEqual([r["kind"] for r in self.records()], ["intent"])

    def test_non_agent_tools_and_garbage_are_ignored_fail_open(self):
        self.assertEqual(self.run_hook({"tool_name": "Bash"}), 0)
        with unittest.mock.patch.object(sys, "stdin", io.StringIO("not json")):
            self.assertEqual(spawn_capture.main(), 0)
        self.assertEqual(self.records(), [])

    def test_feedback_close_writes_terminal_and_rollup_sees_the_cell(self):
        self.run_hook(payload())
        code = feedback.main([
            "close", "toolu_abc123", "--disposition", "accepted",
            "--observed-model", "gpt-5.6-terra", "--note", "clean run",
        ])
        self.assertEqual(code, 0)
        terminal = [r for r in self.records() if r.get("terminal") is True]
        self.assertEqual(len(terminal), 1)
        self.assertEqual(terminal[0]["disposition"], "accepted")
        # "human" member ratified 2026-08-15: a person typed the model id.
        self.assertEqual(terminal[0]["observed_model"]["identity_source"], "human")
        # local-only note: file exists, record carries no note text anywhere
        note = self.home / "notes" / "toolu_abc123.md"
        self.assertEqual(note.read_text(), "clean run\n")
        self.assertNotIn("clean run", json.dumps(self.records()))
        report = rollup(self.home)
        cell = report["cells"][0]
        self.assertEqual((cell["runs"], cell["resolved"]), (1, 1))
        self.assertEqual(cell["dispositions"], {"accepted": 1})

    def test_feedback_close_fails_loudly_on_missing_observed_model(self):
        self.run_hook(payload())
        err = io.StringIO()
        with unittest.mock.patch.object(sys, "stderr", err):
            code = feedback.main(["close", "toolu_abc123", "--disposition", "accepted"])
        self.assertEqual(code, 1)
        self.assertIn("observed_model", err.getvalue())


if __name__ == "__main__":
    unittest.main()
