#!/usr/bin/env python3
"""Thin, local-only adapter for delegating a task to the installed ``agy`` CLI."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
import uuid


CONFIG_ERROR = 2
MODEL_ERROR = 3
STATE_BUDGET_ERROR = 4
PROVIDER_ERROR = 6
PROMPT_LIMIT_BYTES = 64 * 1024
STOP_BYTES = 192 * 1024 * 1024
MAX_STATE_BYTES = 240 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 900
G3_PACKET_REQUIREMENT = (
    "\n\nG3 ACCEPTANCE GATE: Your final report must open with the resolved working "
    "directory (`pwd -P`) and an `ls` of that directory."
)
STRUCTURED_REQUIREMENT = (
    "\n\nSTRUCTURED RESULT: finish by returning the structured result the enforced "
    "schema requires (outcome, summary, claimed_files_changed, verification_attempted, "
    "remaining_risks). List claimed_files_changed as paths relative to your working "
    "directory."
)
SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "delegate-result.schema.json"
CONVERSATION_RE = re.compile(r"^[0-9a-fA-F][0-9a-fA-F-]{7,63}$")
GRAPH_BIN = os.environ.get("DELEGATE_GRAPH_BIN") or "codebase-memory-mcp"
GRAPH_INDEX_TIMEOUT_SECONDS = 180
GRAPH_NOTE = (
    "\n\nCODE GRAPH: this worktree is indexed as codebase-memory-mcp project "
    "`{project}`, rooted at YOUR working directory. Pass `project: \"{project}\"` on "
    "every call and prefer `search_graph` / `trace_path` / `get_code_snippet` over "
    "grepping-and-inferring for structural questions (callers, callees, reachability). "
    "Caveats: the index is a snapshot taken BEFORE your edits, so re-check with "
    "`check_index_coverage` before citing and read the source when freshness is not "
    "`metadata_match`; coverage is best-effort, so an empty graph result is NOT proof "
    "that nothing calls something — confirm every negative or exhaustive claim by "
    "reading. The graph finds things; it does not warrant them."
)


class DelegateError(Exception):
    """A safe, user-facing adapter error with a stable exit status."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def build_run_argv(
    agy_bin: str, profile: str, model: str, log_file: Path, prompt: str,
    workdir: Path, structured: bool = False, resume: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> list[str]:
    """Build the only provider invocation this adapter permits.

    ``--add-dir`` is mandatory: measured 2026-08-14 (twice — sandbox-scratchpad AND
    home-rooted worktrees), headless accept-edits without it writes into Antigravity's
    own scratch workspace (`~/.gemini/antigravity-cli/scratch/`) instead of the cwd,
    while still reporting SUCCESS. The claims_match check caught it live.

    ``--print-timeout`` is mandatory for the same class of reason: it defaults to
    **5m0s** inside antigravity-cli, and the adapter's own ``--timeout`` governs only
    how long this process waits — so a caller asking for 2400 s got a worker killed at
    300. Measured 2026-08-14, twice, on the two longest implementation legs run to that
    date: both died at 291 s and 297 s with
    ``connecting to sandbox server: ... recvmsg: connection reset by peer``, which reads
    like infrastructure flakiness and is not. The read-only legs in the same session
    (27 s, 61 s) finished inside the default and never saw it, which is exactly why the
    cap stayed invisible: it only bites the runs long enough to be worth delegating.

    Kept slightly under the adapter's own deadline so the worker hits ITS timeout first
    and the stream still carries a provider-side result, rather than this process
    reaping it and leaving the run with no explanation of what happened.
    """
    print_timeout = max(60, timeout - 30)
    argv = [agy_bin, "--model", model, "--add-dir", str(workdir),
            "--print-timeout", f"{print_timeout}s"]
    if profile == "review":
        argv.extend(["--mode", "plan", "--sandbox"])
    elif profile == "implementation-auto":
        # --dangerously-skip-permissions removed 2026-08-14: with --sandbox it is not a
        # hard boundary (upstream antigravity-cli issue #36 — bypassSandbox requests get
        # auto-approved). The write boundary is the detached worktree this adapter runs
        # the worker in; permission handling stays with Antigravity's own policy.
        argv.extend(["--mode", "accept-edits", "--sandbox"])
    else:  # argparse validates profiles; keep this helper safe to call directly.
        raise DelegateError(CONFIG_ERROR, "unsupported profile")
    if structured:
        argv.extend(["--json-schema", str(SCHEMA_PATH)])
    if resume is not None:
        argv.extend(["--conversation", resume])
    return [
        *argv,
        "--output-format", "stream-json",
        "--disable-slash-commands",
        "--log-file", str(log_file),
        "-p", prompt,
    ]


def state_tree_size(root: Path) -> int:
    """Return apparent bytes without following directory symlinks."""
    total = 0
    try:
        for directory, _, files in os.walk(root, followlinks=False):
            for name in files:
                try:
                    total += (Path(directory) / name).lstat().st_size
                except FileNotFoundError:
                    continue
    except FileNotFoundError:
        return 0
    return total


def private_directory(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path


def private_log(path: Path):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(descriptor, "wb", buffering=0)


def validate_workspace(value: str) -> Path:
    path = Path(value).expanduser()
    try:
        canonical = path.resolve(strict=True)
    except OSError as exc:
        raise DelegateError(CONFIG_ERROR, "workspace must be an existing directory") from exc
    if not canonical.is_dir():
        raise DelegateError(CONFIG_ERROR, "workspace must be an existing directory")
    return canonical


def read_prompt(value: str) -> str:
    path = Path(value).expanduser()
    if path.is_symlink() or not path.is_file():
        raise DelegateError(CONFIG_ERROR, "prompt file must be a regular non-symlink file")
    try:
        metadata = path.stat()
        if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise DelegateError(CONFIG_ERROR, "prompt file must be private and owned by this user")
        with path.open("rb") as handle:
            payload = handle.read(PROMPT_LIMIT_BYTES + 1)
    except OSError as exc:
        raise DelegateError(CONFIG_ERROR, "prompt file could not be read") from exc
    if len(payload) > PROMPT_LIMIT_BYTES:
        raise DelegateError(CONFIG_ERROR, "prompt file exceeds 64 KiB")
    try:
        prompt = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DelegateError(CONFIG_ERROR, "prompt file must be UTF-8 text") from exc
    if "\x00" in prompt:
        raise DelegateError(CONFIG_ERROR, "prompt file must not contain NUL")
    return prompt


def validate_model(model: str) -> str:
    if not model or not model.strip():
        raise DelegateError(CONFIG_ERROR, "model must be nonempty")
    try:
        length = len(model.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise DelegateError(CONFIG_ERROR, "model must be UTF-8") from exc
    if length > 256:
        raise DelegateError(CONFIG_ERROR, "model exceeds 256 bytes")
    if "\x00" in model:
        raise DelegateError(CONFIG_ERROR, "model must not contain NUL")
    return model


def provider_models(agy_bin: str) -> str:
    try:
        completed = subprocess.run(
            [agy_bin, "models"],
            shell=False,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise DelegateError(MODEL_ERROR, "could not execute agy models") from exc
    if completed.returncode != 0:
        raise DelegateError(MODEL_ERROR, "agy models failed")
    return completed.stdout.decode("utf-8", errors="replace")


def ensure_listed_model(agy_bin: str, model: str) -> None:
    # `agy models` emits tab-separated "<id>\t<display name>" lines; older builds
    # emitted bare ids. Compare against the first tab field so both formats match.
    listing = provider_models(agy_bin)
    listed = {
        line.split("\t", 1)[0].strip()
        for line in listing.splitlines()
        if line.strip()
    }
    if model not in listed:
        raise DelegateError(MODEL_ERROR, "requested model is not listed by agy")


def emit_status(status: dict[str, object]) -> None:
    # Deliberately omit prompt and provider output from this status surface.
    print(json.dumps(status, separators=(",", ":"), ensure_ascii=False), file=sys.stderr)


def append_ledger(state_root: Path, status: dict[str, object]) -> None:
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **status}
    descriptor = os.open(
        state_root / "jobs.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
    )
    with os.fdopen(descriptor, "a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n")


def git_worktree(workspace: Path, run_dir: Path) -> Path:
    probe = subprocess.run(
        ["git", "-C", str(workspace), "rev-parse", "--git-dir"],
        shell=False, check=False, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if probe.returncode != 0:
        raise DelegateError(CONFIG_ERROR, "implementation workspace must be a git repository")
    worktree = run_dir / "worktree"
    made = subprocess.run(
        ["git", "-C", str(workspace), "worktree", "add", "--detach", str(worktree), "HEAD"],
        shell=False, check=False, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    if made.returncode != 0:
        raise DelegateError(PROVIDER_ERROR, "could not create the delegation worktree")
    return worktree


def index_worktree(
    worktree: Path, run_id: str, timeout: float = GRAPH_INDEX_TIMEOUT_SECONDS,
) -> str | None:
    """Index the per-run worktree so graph tools are rooted where the worker EDITS.

    The worktree path carries a per-run UUID, so the caller cannot pre-index it: any
    project the caller indexed at the `--workspace` path is rooted in a DIFFERENT tree.
    Measured 2026-08-16 (chatgpt-cli PR #13, conversation 1bf333b7): a worker told to
    use a project indexed at the workspace path was editing this worktree instead, and
    `index_status` reported `canonical_root` as the ORIGINAL repository — a third tree,
    on a different branch — so `check_index_coverage` resolved against files belonging
    to none of the work. It happened to answer `metadata_changed`, the safe advice, by
    the wrong route.

    `--mode full` is not a preference. `fast` and `moderate` apply the tool's built-in
    skip-list, which drops whole source directories and still reports `status: indexed`
    — on that repository, 97 nodes against full's 2102. Let the repository's own
    `.cbmignore` decide exclusions; a mode that silently drops the source is
    indistinguishable from one that worked.

    Best-effort by construction: the graph is an accelerator, not a dependency, so a
    missing binary, a non-zero exit, or a slow index degrades to None and the worker
    simply gets no graph note. It must never fail a delegation that would otherwise run.
    """
    project = f"delegation-{run_id}"
    try:
        indexed = subprocess.run(
            [GRAPH_BIN, "cli", "index_repository",
             "--repo-path", str(worktree), "--mode", "full", "--name", project],
            shell=False, check=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return project if indexed.returncode == 0 else None


def drop_graph_project(project: str) -> bool:
    """Discard a run's index. Paired with pruning, so indexes track live worktrees.

    Only called when the worktree itself is pruned for having produced no changes: a
    worktree that KEPT a diff is about to be graded, and its graph is the instrument
    for that. Best-effort like the indexing it undoes — never raises;
    returns True only when the deletion is confirmed.
    """
    try:
        dropped = subprocess.run(
            [GRAPH_BIN, "cli", "delete_project", "--project", project],
            shell=False, check=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return dropped.returncode == 0


def worktree_changes(worktree: Path) -> list[str]:
    listing = subprocess.run(
        ["git", "-C", str(worktree), "status", "--porcelain"],
        shell=False, check=False, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    return sorted(
        line[3:].strip()
        for line in listing.stdout.decode("utf-8", errors="replace").splitlines()
        if line.strip()
    )


def prune_worktree(workspace: Path, worktree: Path) -> None:
    subprocess.run(
        ["git", "-C", str(workspace), "worktree", "remove", "--force", str(worktree)],
        shell=False, check=False, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def parse_stream(stdout_log: Path) -> dict[str, object]:
    """Extract telemetry from a stream-json capture; tolerate any non-JSON noise.

    Event shape observed live 2026-08-14 (agy 1.1.13): init / step_update / result,
    result carrying conversation_id, status, and usage.total_tokens. Permission-denial
    events were NOT observed; the marker scan below is defensive and Unchecked against
    a real denial.
    """
    telemetry: dict[str, object] = {
        "conversation_id": None, "provider_status": None,
        "total_tokens": None, "permission_suspect": 0, "structured": None,
    }
    try:
        lines = stdout_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return telemetry
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("event")
        if kind == "result":
            result = event.get("result") or {}
            telemetry["conversation_id"] = result.get("conversation_id")
            telemetry["provider_status"] = result.get("status")
            telemetry["total_tokens"] = (result.get("usage") or {}).get("total_tokens")
            telemetry["structured"] = result.get("structured_output")
        elif kind != "init":  # init lists permission tools; never a denial
            lowered = line.lower()
            if "permission" in lowered and any(
                marker in lowered for marker in ("denied", "refused", "not allowed")
            ):
                telemetry["permission_suspect"] = int(telemetry["permission_suspect"]) + 1
    return telemetry


def terminate(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()


def run_provider(
    argv: list[str], workspace: Path, state_root: Path, stdout_log: Path, stderr_log: Path, timeout: int
) -> tuple[int | str, bool]:
    """Capture a provider run while enforcing its timeout and state budget."""
    reason: int | str | None = None
    with private_log(stdout_log) as stdout_handle, private_log(stderr_log) as stderr_handle:
        try:
            process = subprocess.Popen(
                argv,
                shell=False,
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as exc:
            raise DelegateError(PROVIDER_ERROR, "could not execute agy") from exc

        selector = selectors.DefaultSelector()
        assert process.stdout is not None and process.stderr is not None
        selector.register(process.stdout, selectors.EVENT_READ, stdout_handle)
        selector.register(process.stderr, selectors.EVENT_READ, stderr_handle)
        deadline = time.monotonic() + timeout
        terminated_at: float | None = None
        while selector.get_map() or process.poll() is None:
            if reason is None and state_tree_size(state_root) >= STOP_BYTES:
                reason = "state_budget"
                terminate(process)
                terminated_at = time.monotonic()
            elif reason is None and time.monotonic() >= deadline:
                reason = "timeout"
                terminate(process)
                terminated_at = time.monotonic()
            elif (
                reason is not None
                and process.poll() is None
                and terminated_at is not None
                and time.monotonic() - terminated_at >= 2
            ):
                process.kill()

            for key, _ in selector.select(0.1):
                data = os.read(key.fileobj.fileno(), 64 * 1024)
                if not data:
                    selector.unregister(key.fileobj)
                    continue
                if reason is None and state_tree_size(state_root) + len(data) >= STOP_BYTES:
                    reason = "state_budget"
                    terminate(process)
                    terminated_at = time.monotonic()
                    continue
                if reason is None:
                    key.data.write(data)

        return (reason if reason is not None else process.returncode), reason is not None


def command_models(args: argparse.Namespace) -> int:
    listing = provider_models(args.agy_bin)
    sys.stdout.write(listing)
    return 0


def command_run(args: argparse.Namespace) -> int:
    if not 1 <= args.timeout <= 3600:
        raise DelegateError(CONFIG_ERROR, "timeout must be from 1 to 3600 seconds")
    model = validate_model(args.model)
    workspace = validate_workspace(args.workspace)
    resume = args.resume_conversation
    if resume is not None and not CONVERSATION_RE.fullmatch(resume):
        raise DelegateError(CONFIG_ERROR, "malformed conversation id")
    prompt = read_prompt(args.prompt_file) + G3_PACKET_REQUIREMENT
    if args.structured:
        prompt += STRUCTURED_REQUIREMENT
    ensure_listed_model(args.agy_bin, model)

    state_root = private_directory(Path(args.state_root).expanduser())
    if state_tree_size(state_root) >= STOP_BYTES or state_tree_size(state_root) >= MAX_STATE_BYTES:
        raise DelegateError(STATE_BUDGET_ERROR, "state budget admission refused")
    run_dir = private_directory(state_root / str(uuid.uuid4()))
    provider_log = run_dir / "provider.log"
    with private_log(provider_log):
        pass
    stdout_log = run_dir / "stdout.log"
    stderr_log = run_dir / "stderr.log"
    worktree = (
        git_worktree(workspace, run_dir) if args.profile == "implementation-auto" else None
    )
    run_cwd = worktree if worktree is not None else workspace
    # AFTER the worktree exists, never before: its path carries this run's UUID, so a
    # project indexed by the caller is rooted in a different tree than the one the
    # worker edits. That ordering is the whole defect this closes.
    # Indexing spends the caller's deadline, never adds to it: at most a quarter of it.
    started = time.monotonic()
    graph_project = (
        index_worktree(
            worktree, run_dir.name, min(GRAPH_INDEX_TIMEOUT_SECONDS, args.timeout / 4),
        )
        if worktree is not None and args.graph_index
        else None
    )
    if graph_project is not None:
        prompt += GRAPH_NOTE.format(project=graph_project)
    spent = round(time.monotonic() - started) if worktree is not None and args.graph_index else 0
    remaining = max(1, args.timeout - spent)
    argv = build_run_argv(
        args.agy_bin, args.profile, model, provider_log, prompt,
        workdir=run_cwd, structured=args.structured, resume=resume,
        timeout=remaining,
    )
    exit_value, stopped = run_provider(
        argv, run_cwd, state_root, stdout_log, stderr_log, remaining,
    )
    try:
        sys.stdout.write(stdout_log.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass
    status: dict[str, object] = {
        "profile": args.profile, "model": model, "exit": exit_value,
        "run_dir": str(run_dir), **parse_stream(stdout_log),
    }
    if worktree is not None:
        changed = worktree_changes(worktree)
        graph_retained = graph_project is not None
        if not changed:
            prune_worktree(workspace, worktree)
            if graph_project is not None:
                graph_retained = not drop_graph_project(graph_project)
        status["worktree"] = str(worktree)
        status["changed_files"] = changed
        # TWO FACTS, AND COLLAPSING THEM LOSES THE ONE THAT MATTERS. `graph_project` is
        # what the worker was TOLD — null means it got no graph, which is the thing a
        # grader must not mistake for "had one and ignored it". `graph_project_retained`
        # is whether that index still exists to query: false after an unchanged worktree
        # is pruned and its index dropped with it. Nulling the name on prune (the first
        # cut of this) made a successful index indistinguishable from a failed one in
        # the status — caught by a live smoke run, not by the unit tests, because the
        # stub cases all produced a changed file.
        status["graph_project"] = graph_project
        status["graph_project_retained"] = graph_retained
        structured = status.get("structured")
        if isinstance(structured, dict) and isinstance(
            structured.get("claimed_files_changed"), list
        ):
            # The worker's claim is communication; the porcelain listing is the
            # observation. A mismatch is surfaced for the caller to adjudicate.
            # Workers claim absolute paths; normalize the ones under the worktree
            # (both the literal and the symlink-resolved spelling — /var vs
            # /private/var on macOS).
            prefixes = {str(worktree) + "/", str(worktree.resolve()) + "/"}
            def relative(path: object) -> str:
                text = str(path)
                for prefix in prefixes:
                    if text.startswith(prefix):
                        return text[len(prefix):]
                return text
            claimed = sorted(relative(p) for p in structured["claimed_files_changed"])
            status["claims_match"] = claimed == changed
    emit_status(status)
    append_ledger(state_root, status)
    return 0 if not stopped and exit_value == 0 else PROVIDER_ERROR


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    models = commands.add_parser("models")
    models.add_argument("--agy-bin", default="agy")
    models.set_defaults(handler=command_models)
    run = commands.add_parser("run")
    run.add_argument("--profile", required=True, choices=("review", "implementation-auto"))
    run.add_argument("--model", required=True)
    run.add_argument("--workspace", required=True)
    run.add_argument("--prompt-file", required=True)
    run.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    run.add_argument("--structured", action="store_true")
    run.add_argument("--resume-conversation")
    run.add_argument("--state-root", default=str(Path.home() / ".codex/state/delegate-to-antigravity"))
    run.add_argument("--agy-bin", default="agy")
    # Default ON: a worker holding graph tools rooted in the wrong tree is the defect
    # this closes, and opt-in defaults are the ones nobody opts into. Off for callers
    # who do not want a per-run index built, or who have no graph binary worth invoking.
    run.add_argument("--no-graph-index", dest="graph_index", action="store_false")
    run.set_defaults(graph_index=True)
    run.set_defaults(handler=command_run)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.handler(args)
    except DelegateError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    raise SystemExit(main())
