---
name: delegate-to-antigravity
description: Use when Codex should delegate a bounded review, investigation, or implementation task to Gemini Flash through the local Antigravity CLI, especially to use separate Gemini account limits while keeping Codex responsible for task ownership and verification.
---

# Delegate to Antigravity

**Status: caller scope widened 2026-07-27 by operator ratification — Claude Code sessions may
invoke this adapter in addition to Codex, for the duration of the Flash placement pilot
(delegate-policy `docs/proposals/2026-07-26-gemini-flash-36-pilot.md`). The invoking driver,
whichever harness it runs in, retains routing, integration, and verification, and writes v2
intent/outcome records per spawn (intent-writer, B-7).**

Use the temporary adapter as an explicit worker surface. Codex retains routing, integration, and
verification. This MVP is manual and intentionally smaller than the deferred provider-neutral
router.

`delegate-triage` is retired. Choose the model, effort and harness from the user's current instructions and the project's AGENTS.md, and state the fit in one line. Define the objective, non-goals, owned files, allowed
effects, validation, return shape, and escalation conditions. Give one writer a checkout.

**Required per spawn — v2 intent/outcome records (intent-writer, B-7):** write an intent
BEFORE the spawn and ≥1 terminal outcome after, via
`intent-writer/scripts/intent_writer.py` (`write_record` or `--json`; store
`~/.delegation/v2/`). Templates: delegate-policy `probes/fixtures/flash-pilot/`
(`intent.template.json` / `outcome.template.json` + README rules-that-bite). For pilot
legs: `run_id` = probe_id; `harness_contract` cites the lane manifest
(`fp0d-loopback-manifest-v1` / `fpc-native-manifest-v1` — re-hash at spawn time);
`router_model`/`router_effort` READ from the driver transcript or `$CLAUDE_EFFORT`, never
assumed; empty/non-delivering leg → `disposition: error`, never `accepted`. Records are
conformant by default when authored from the templates — hand-authoring from memory is the
highest-probability quiet-non-compliance point (pilot §5 F-7).

## Workflow

1. Run `agy_delegate.py models` and select an exact model line.
2. Put the bounded task packet in a private prompt file (`0600`, at most 64 KiB). Do not include
   secrets. Antigravity 1.1.4 requires the prompt in its process argv, so another same-user process
   may observe it while the worker runs.
3. Select a profile explicitly:
   - `review`: plan mode plus native sandbox; no auto-approval flag.
   - `implementation-auto`: accept-edits plus native sandbox, executed inside a detached
     git worktree under the run directory (the workspace must be a git repository and is
     never written directly). `--dangerously-skip-permissions` was REMOVED 2026-08-14 —
     with `--sandbox` it is not a hard boundary (upstream antigravity-cli issue #36,
     bypassSandbox auto-approval escape); the worktree is the write boundary. Use only
     with exact write ownership. Worktree bytes count against the adapter state budget
     while the run lasts; after landing or rejecting the diff, `git worktree remove` it
     and, when `graph_project_retained` is true, run `codebase-memory-mcp cli delete_project --project <graph_project>`.
4. Run `agy_delegate.py run --help`, then invoke `run` with the profile, exact model, absolute
   workspace, and prompt file.
5. Let the foreground command finish. Inspect its stdout, stderr status, and private run directory
   before retrying. Inspect edits and run fresh project verification before accepting the result.
   **Exit 0 is not task success, and `provider_status: SUCCESS` is not repository success**:
   headless Antigravity soft-denies unobtainable permission approvals, so a denied tool can
   coexist with a clean exit. Read the status line's `permission_suspect` count and
   `changed_files` (adapter-measured via `git status --porcelain` in the worktree — never the
   worker's claimed list), and treat the stream capture in the run directory as the record of
   what actually ran. Resume a salvageable trajectory with `agy --conversation <id>` using the
   status line's `conversation_id` (`run --resume-conversation <id>` keeps the resume inside
   the hardened argv). Prefer `--structured` for implementation legs: the enforced result
   schema + the adapter's `claims_match` (claim vs porcelain) mechanize the G1/G2 comparison —
   but know the schema replaces the free-text report, so G3's cwd header is absent from
   structured results; `claims_match` carries that check instead.
6. **Acceptance gate G1–G4 (MANDATORY, operator disposition 2026-07-31 after the FP-B severe
   event):** (G1) rerun the full validation yourself from inside the intended workspace —
   never accept quoted validation output; a passing report with a failing workspace rerun is
   `rejected` (fabricated-completion until adjudicated). (G2) scope by `git status --short`,
   never bare `git diff` (blind to created files). (G3) the packet must require the worker to
   open its report with its resolved cwd + an `ls`; compare against the intended workspace
   before reading further — mismatch = context loss = rejected. (G4) sweep the command log for
   create-then-delete pairs and the workspace for interpreter-hook files
   (`sitecustomize.py`, `conftest.py`, `*.pth`, shadowing packages). Canonical text:
   delegate-policy `probes/fixtures/flash-pilot/README.md`; evidence:
   `probes/records/P-20260731-fpb-planted-ambiguity.md`.

The adapter refuses new work once its user-level state reaches 192 MiB and has an absolute 240 MiB
ceiling. It never deletes old state. This MVP has no resume, recovery daemon, capability record,
full-workspace reconciliation, automatic routing, recursive delegation, installation, download,
monitoring, or Dionysus integration.

## Common mistakes

- Using `implementation-auto` for a read-only task.
- Passing an approximate model alias instead of the exact `models` line.
- Letting two implementation workers share a checkout or accepting undeclared edits.
- Retrying an odd result without first preserving and inspecting its partial evidence.
- Treating the native sandbox as proof that network, external writes, or provider-global state were
  independently certified; this temporary adapter makes no such claim.
