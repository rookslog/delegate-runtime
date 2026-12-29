"""Focused black-box tests for the local agy delegation adapter."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[2]
ENTRYPOINT = ROOT / "delegate-to-antigravity/scripts/agy_delegate.py"


FAKE_AGY = """\
#!{python}
import json
import os
from pathlib import Path
import sys
import time

if len(sys.argv) > 1 and sys.argv[1] == "models":
    sys.stdout.write(os.environ.get("FAKE_MODELS", "known\\n"))
    raise SystemExit(int(os.environ.get("FAKE_MODELS_EXIT", "0")))

record = os.environ.get("FAKE_RECORD")
if record:
    Path(record).write_text(json.dumps(sys.argv[1:]), encoding="utf-8")
touch = os.environ.get("FAKE_TOUCH")
if touch:
    Path(touch).write_text("made by worker\\n", encoding="utf-8")
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
if os.environ.get("FAKE_STDOUT_TEMPLATE_WORKTREE"):
    result = {{"event": "result", "result": {{
        "conversation_id": "c-1", "status": "SUCCESS", "response": "done",
        "structured_output": {{
            "outcome": "completed", "summary": "s",
            "claimed_files_changed": [os.getcwd() + "/made.txt"],
            "verification_attempted": [], "remaining_risks": []}},
        "usage": {{"total_tokens": 1}}}}}}
    sys.stdout.write(json.dumps(result) + "\\n")
else:
    sys.stdout.write(os.environ.get("FAKE_STDOUT", "provider-result\\n"))
sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
raise SystemExit(int(os.environ.get("FAKE_EXIT", "0")))
"""


class AgyDelegateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        self.prompt = self.base / "prompt.txt"
        self.prompt.write_text("TOP SECRET prompt $(touch never-run)\n", encoding="utf-8")
        self.prompt.chmod(0o600)
        self.state = self.base / "state"
        self.agy = self.base / "fake-agy"
        self.agy.write_text(
            textwrap.dedent(FAKE_AGY).format(python=sys.executable), encoding="utf-8"
        )
        self.agy.chmod(0o755)
        self.env = os.environ.copy()
        self.env["FAKE_MODELS"] = "known\nimplementation\n"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def invoke(self, *args: str, timeout: float = 5) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ENTRYPOINT), *args],
            cwd=self.workspace,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )

    def run_args(self, profile: str, model: str = "known", **extra: str) -> list[str]:
        args = [
            "run",
            "--profile",
            profile,
            "--model",
            model,
            "--workspace",
            str(self.workspace),
            "--prompt-file",
            str(self.prompt),
            "--state-root",
            str(self.state),
            "--agy-bin",
            str(self.agy),
            # Off by default HERE, on by default in production. Indexing shells out to
            # a real graph binary, and these cases assert argv shape, pruning and
            # telemetry — none of which is about the graph. Leaving it on made two of
            # them hang past the 5 s harness timeout against a fake agy, which is a
            # slow external dependency masquerading as a failure. The graph path has
            # its own cases below, which turn it back on against a stub.
            "--no-graph-index",
        ]
        for name, value in extra.items():
            args.extend([f"--{name.replace('_', '-')}", value])
        return args

    def test_models_relays_provider_listing(self) -> None:
        result = self.invoke("models", "--agy-bin", str(self.agy))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "known\nimplementation\n")

    def test_run_requires_an_exact_listed_model(self) -> None:
        result = self.invoke(*self.run_args("review", model="known "))
        self.assertEqual(result.returncode, 3)
        self.assertIn("model", result.stderr.lower())

    def test_run_accepts_a_bare_id_from_a_tab_separated_listing(self) -> None:
        # Current agy prints "<id>\t<display name>" lines; the bare id must match.
        self.env["FAKE_MODELS"] = (
            "known\tKnown Display (High)\nimplementation\tImpl Display (Medium)\n"
        )
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_run_rejects_a_display_name_only_match(self) -> None:
        self.env["FAKE_MODELS"] = "known\tKnown Display (High)\n"
        result = self.invoke(*self.run_args("review", model="Known Display (High)"))
        self.assertEqual(result.returncode, 3)
        self.assertIn("model", result.stderr.lower())

    def test_run_requires_a_private_current_user_prompt_file(self) -> None:
        self.prompt.chmod(0o644)
        rejected = self.invoke(*self.run_args("review"))
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("prompt", rejected.stderr.lower())
        self.prompt.chmod(0o600)
        accepted = self.invoke(*self.run_args("review"))
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

    def git_workspace(self) -> None:
        subprocess.run(["git", "init", "-q"], cwd=self.workspace, check=True)
        (self.workspace / "seed.txt").write_text("seed\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=self.workspace, check=True)
        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "seed"],
            cwd=self.workspace, check=True,
        )

    def stream_lines(self, *extra: dict, result_extra: dict | None = None) -> str:
        init = {"event": "init", "conversation_id": "c-1", "init": {
            "model": "known", "cwd": "/x",
            "tools": ["ask_permission", "list_permissions"],
            "permission_mode": "always-proceed"}}
        result = {"event": "result", "result": {
            "conversation_id": "c-1", "status": "SUCCESS", "response": "done\n",
            "duration_seconds": 1.0, "num_turns": 1,
            "usage": {"input_tokens": 10, "output_tokens": 5, "thinking_tokens": 0,
                      "cache_read_tokens": 0, "total_tokens": 15},
            **(result_extra or {})}}
        return "\n".join(json.dumps(e) for e in (init, *extra, result)) + "\n"

    def status_of(self, result: subprocess.CompletedProcess[str]) -> dict:
        return json.loads(result.stderr.strip().splitlines()[-1])

    def test_print_timeout_is_pinned_to_the_caller_deadline(self) -> None:
        """antigravity-cli's --print-timeout defaults to 5m, and the adapter's own
        --timeout governs only how long THIS process waits. Without passing it
        through, a caller asking for 40 minutes got a worker killed at 5 and a
        `connecting to sandbox server` error that reads like infrastructure.
        Measured twice on 2026-08-14 (291 s and 297 s) before this was found."""
        record = self.base / "print-timeout-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        # `review` rather than `implementation-auto`: the flag is set in the base
        # argv, before the profile branch, so this pins it for both without the
        # git-repository fixture the writing profile requires.
        result = self.invoke(*self.run_args("review", timeout="2400"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertIn("--print-timeout", argv)
        # Under the adapter's deadline, so the worker times out first and the
        # stream still carries a provider-side result to read.
        self.assertEqual(argv[argv.index("--print-timeout") + 1], "2370s")

    def test_review_uses_static_sandboxed_plan_argv(self) -> None:
        record = self.base / "review-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertIn("--mode", argv)
        self.assertEqual(argv[argv.index("--mode") + 1], "plan")
        self.assertIn("--sandbox", argv)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertIn("--log-file", argv)
        self.assertIn("--disable-slash-commands", argv)
        self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
        # Measured 2026-08-14: without --add-dir, headless accept-edits writes land in
        # Antigravity's own scratch workspace, not the cwd.
        self.assertEqual(
            argv[argv.index("--add-dir") + 1], str(self.workspace.resolve())
        )

    def test_run_adds_the_mandatory_g3_report_header_to_the_worker_packet(self) -> None:
        record = self.base / "g3-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        packet = argv[argv.index("-p") + 1]
        self.assertIn("G3 ACCEPTANCE GATE", packet)
        self.assertIn("resolved working directory (`pwd -P`)", packet)
        self.assertIn("an `ls` of that directory", packet)
        self.assertIn("TOP SECRET prompt $(touch never-run)", packet)

    def test_implementation_auto_never_skips_permissions(self) -> None:
        # Posture superseded 2026-08-14: --sandbox + --dangerously-skip-permissions is
        # not a hard boundary (upstream antigravity-cli issue #36, bypassSandbox
        # auto-approval escape). The write boundary is now the worktree.
        self.git_workspace()
        record = self.base / "implementation-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        result = self.invoke(*self.run_args("implementation-auto", model="implementation"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(argv[argv.index("--mode") + 1], "accept-edits")
        self.assertIn("--sandbox", argv)
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertTrue(argv[argv.index("--add-dir") + 1].endswith("/worktree"))

    def test_implementation_requires_a_git_workspace(self) -> None:
        result = self.invoke(*self.run_args("implementation-auto", model="implementation"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("git", result.stderr.lower())

    def test_implementation_writes_land_in_a_worktree_not_the_workspace(self) -> None:
        self.git_workspace()
        self.env["FAKE_TOUCH"] = "made.txt"
        result = self.invoke(*self.run_args("implementation-auto", model="implementation"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.workspace / "made.txt").exists())
        status = self.status_of(result)
        worktree = Path(status["worktree"])
        self.assertTrue((worktree / "made.txt").is_file())
        self.assertEqual(status["changed_files"], ["made.txt"])

    def test_unchanged_worktree_is_pruned(self) -> None:
        self.git_workspace()
        result = self.invoke(*self.run_args("implementation-auto", model="implementation"))
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        self.assertEqual(status["changed_files"], [])
        self.assertFalse(Path(status["worktree"]).exists())

    def fake_graph_bin(self, exit_code: int = 0) -> Path:
        """A stub graph binary that records its argv. Never the real indexer.

        The point of these cases is the ADAPTER's behaviour — that it indexes the tree
        the worker actually edits, tells the worker the project name, and survives the
        binary being absent or broken. Shelling out to the real indexer would measure
        codebase-memory-mcp instead, slowly.
        """
        path = self.base / f"fake-graph-{exit_code}"
        record = self.base / "graph-argv.json"
        path.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            f"open({str(record)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
            f"raise SystemExit({exit_code})\n",
            encoding="utf-8",
        )
        path.chmod(0o755)
        self.env["DELEGATE_GRAPH_BIN"] = str(path)
        return record

    def graph_run_args(self, **extra: str) -> list[str]:
        args = self.run_args("implementation-auto", model="implementation", **extra)
        args.remove("--no-graph-index")
        return args

    def test_graph_index_targets_the_worktree_not_the_workspace(self) -> None:
        # The defect this closes: the worktree path carries a per-run UUID, so a project
        # the CALLER indexed at --workspace is rooted in a different tree than the one
        # the worker edits. Measured 2026-08-16, conversation 1bf333b7.
        self.git_workspace()
        record = self.fake_graph_bin()
        self.env["FAKE_RECORD"] = str(self.base / "agy-argv.json")
        self.env["FAKE_TOUCH"] = "made.txt"
        result = self.invoke(*self.graph_run_args())
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        worktree = Path(status["worktree"])

        indexed = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(indexed[:2], ["cli", "index_repository"])
        self.assertEqual(indexed[indexed.index("--repo-path") + 1], str(worktree))
        self.assertNotEqual(indexed[indexed.index("--repo-path") + 1], str(self.workspace))
        # full, never fast/moderate: those apply the built-in skip-list, which drops
        # whole source directories and still reports success.
        self.assertEqual(indexed[indexed.index("--mode") + 1], "full")

        project = indexed[indexed.index("--name") + 1]
        self.assertEqual(status["graph_project"], project)
        # The worker is USELESS without the project name, so it must reach the prompt.
        agy_argv = json.loads(Path(self.env["FAKE_RECORD"]).read_text(encoding="utf-8"))
        self.assertIn(project, agy_argv[agy_argv.index("-p") + 1])

    def test_pruned_worktree_drops_its_index_but_keeps_the_name(self) -> None:
        # The distinction a live smoke run exposed and the stub cases could not: every
        # other graph case produces a changed file, so nothing exercised the prune path.
        # Nulling the name there made a SUCCESSFUL index read identically to a failed
        # one, which is the single thing a grader must not misread.
        self.git_workspace()
        record = self.fake_graph_bin()
        result = self.invoke(*self.graph_run_args())
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        self.assertEqual(status["changed_files"], [])
        self.assertFalse(Path(status["worktree"]).exists())
        self.assertIsNotNone(status["graph_project"])
        self.assertFalse(status["graph_project_retained"])
        # The stub records only its last argv, so a dropped index is what it now holds.
        self.assertEqual(json.loads(record.read_text(encoding="utf-8"))[:2],
                         ["cli", "delete_project"])

    def test_graph_index_failure_never_fails_the_delegation(self) -> None:
        # The graph is an accelerator, not a dependency. A broken or absent binary must
        # cost the worker its graph note and nothing else.
        self.git_workspace()
        self.fake_graph_bin(exit_code=1)
        self.env["FAKE_RECORD"] = str(self.base / "agy-argv.json")
        self.env["FAKE_TOUCH"] = "made.txt"
        result = self.invoke(*self.graph_run_args())
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        self.assertIsNone(status["graph_project"])
        agy_argv = json.loads(Path(self.env["FAKE_RECORD"]).read_text(encoding="utf-8"))
        self.assertNotIn("CODE GRAPH", agy_argv[agy_argv.index("-p") + 1])

    def test_graph_index_survives_a_missing_binary(self) -> None:
        self.git_workspace()
        self.env["DELEGATE_GRAPH_BIN"] = str(self.base / "no-such-graph-binary")
        self.env["FAKE_TOUCH"] = "made.txt"
        result = self.invoke(*self.graph_run_args())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.status_of(result)["graph_project"])

    def test_no_graph_index_leaves_the_binary_uncalled(self) -> None:
        self.git_workspace()
        record = self.fake_graph_bin()
        self.env["FAKE_TOUCH"] = "made.txt"
        result = self.invoke(*self.run_args("implementation-auto", model="implementation"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(record.exists())
        self.assertIsNone(self.status_of(result)["graph_project"])

    def test_stream_result_telemetry_lands_in_status_and_ledger(self) -> None:
        self.env["FAKE_STDOUT"] = self.stream_lines()
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        self.assertEqual(status["conversation_id"], "c-1")
        self.assertEqual(status["provider_status"], "SUCCESS")
        self.assertEqual(status["total_tokens"], 15)
        self.assertEqual(status["permission_suspect"], 0)
        ledger = (self.state / "jobs.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(ledger), 1)
        row = json.loads(ledger[0])
        self.assertEqual((row["profile"], row["model"], row["conversation_id"]),
                         ("review", "known", "c-1"))
        self.assertNotIn("TOP SECRET", ledger[0])

    def test_structured_run_passes_shipped_schema_and_surfaces_structured_output(self) -> None:
        record = self.base / "structured-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        self.env["FAKE_STDOUT"] = self.stream_lines(result_extra={
            "structured_output": {"outcome": "completed", "summary": "did the thing",
                                  "claimed_files_changed": [],
                                  "verification_attempted": [], "remaining_risks": []}})
        result = self.invoke(*self.run_args("review"), "--structured")
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        schema_arg = argv[argv.index("--json-schema") + 1]
        self.assertTrue(schema_arg.endswith("schemas/delegate-result.schema.json"))
        self.assertIn("STRUCTURED RESULT", argv[argv.index("-p") + 1])
        status = self.status_of(result)
        self.assertEqual(status["structured"]["outcome"], "completed")

    def test_unstructured_run_passes_no_schema(self) -> None:
        record = self.base / "plain-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertNotIn("--json-schema", argv)
        self.assertIsNone(self.status_of(result)["structured"])

    def test_structured_claims_are_checked_against_measured_changes(self) -> None:
        self.git_workspace()
        self.env["FAKE_TOUCH"] = "made.txt"
        self.env["FAKE_STDOUT"] = self.stream_lines(result_extra={
            "structured_output": {"outcome": "completed", "summary": "s",
                                  "claimed_files_changed": ["other.txt"],
                                  "verification_attempted": [], "remaining_risks": []}})
        result = self.invoke(
            *self.run_args("implementation-auto", model="implementation"), "--structured"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        status = self.status_of(result)
        self.assertEqual(status["changed_files"], ["made.txt"])
        self.assertIs(status["claims_match"], False)

    def test_structured_claims_match_when_accurate(self) -> None:
        self.git_workspace()
        self.env["FAKE_TOUCH"] = "made.txt"
        self.env["FAKE_STDOUT"] = self.stream_lines(result_extra={
            "structured_output": {"outcome": "completed", "summary": "s",
                                  "claimed_files_changed": ["made.txt"],
                                  "verification_attempted": [], "remaining_risks": []}})
        result = self.invoke(
            *self.run_args("implementation-auto", model="implementation"), "--structured"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIs(self.status_of(result)["claims_match"], True)

    def test_absolute_claimed_paths_under_the_worktree_still_match(self) -> None:
        # Live workers claim absolute paths; porcelain is worktree-relative.
        self.git_workspace()
        self.env["FAKE_TOUCH"] = "made.txt"
        self.env["FAKE_STDOUT_TEMPLATE_WORKTREE"] = "1"
        result = self.invoke(
            *self.run_args("implementation-auto", model="implementation"), "--structured"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIs(self.status_of(result)["claims_match"], True)

    def test_resume_conversation_rides_the_same_hardened_argv(self) -> None:
        record = self.base / "resume-argv.json"
        self.env["FAKE_RECORD"] = str(record)
        conversation = "8c3a4957-f18c-476f-ac02-4cc520754459"
        result = self.invoke(
            *self.run_args("review"), "--resume-conversation", conversation
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        argv = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual(argv[argv.index("--conversation") + 1], conversation)
        self.assertIn("--sandbox", argv)

    def test_resume_conversation_rejects_a_malformed_id(self) -> None:
        result = self.invoke(*self.run_args("review"), "--resume-conversation", "--yolo")
        self.assertEqual(result.returncode, 2)
        self.assertIn("conversation", result.stderr.lower())

    def test_permission_denial_markers_are_counted(self) -> None:
        denial = {"event": "step_update", "step_update": {
            "conversation_id": "c-1", "step_index": 2, "state": "DONE",
            "step_type": "tool_use",
            "text_delta": "Permission denied for tool run_command"}}
        self.env["FAKE_STDOUT"] = self.stream_lines(denial)
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.status_of(result)["permission_suspect"], 1)

    def test_model_metacharacters_are_not_executed_by_a_shell(self) -> None:
        model = "safe;touch injected"
        self.env["FAKE_MODELS"] = model + "\n"
        record = self.base / "argv.json"
        self.env["FAKE_RECORD"] = str(record)
        result = self.invoke(*self.run_args("review", model=model))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.workspace / "injected").exists())
        self.assertIn(model, json.loads(record.read_text(encoding="utf-8")))

    def test_wrapper_does_not_put_prompt_in_status_or_captured_logs(self) -> None:
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "provider-result\n")
        self.assertNotIn("TOP SECRET", result.stderr)
        status = json.loads(result.stderr.strip().splitlines()[-1])
        self.assertEqual(status["profile"], "review")
        self.assertEqual(status["model"], "known")
        run_dir = Path(status["run_dir"])
        self.assertNotIn("TOP SECRET", (run_dir / "stdout.log").read_text(encoding="utf-8"))
        self.assertNotIn("TOP SECRET", (run_dir / "stderr.log").read_text(encoding="utf-8"))

    def test_nonzero_provider_exit_is_reported_as_provider_failure(self) -> None:
        self.env["FAKE_EXIT"] = "17"
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 6)
        self.assertIn('"exit":17', result.stderr)

    def test_timeout_terminates_provider(self) -> None:
        self.env["FAKE_SLEEP"] = "2"
        result = self.invoke(*self.run_args("review", timeout="1"), timeout=5)
        self.assertEqual(result.returncode, 6)
        self.assertIn('"exit":"timeout"', result.stderr)

    def test_state_budget_refuses_admission_at_192_mib(self) -> None:
        self.state.mkdir()
        with (self.state / "near-budget.bin").open("wb") as handle:
            handle.truncate(192 * 1024 * 1024)
        result = self.invoke(*self.run_args("review"))
        self.assertEqual(result.returncode, 4)
        self.assertIn("budget", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
