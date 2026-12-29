# Codex → Antigravity Gemini Flash adapter (temporary MVP)

This manual adapter lets Codex run one bounded Gemini worker through the already-installed `agy`
CLI. It is a temporary bridge to the deferred provider-neutral router, not a certified isolation
boundary. (Caller scope widened 2026-07-27, operator-ratified: Claude Code sessions may also
invoke it for the Flash placement pilot — see SKILL.md `Status:`.)

## Use it

List exact model names:

```bash
python3 scripts/agy_delegate.py models
```

Create a private task packet, then run a read-only investigation:

```bash
chmod 600 /private/path/task.txt
python3 scripts/agy_delegate.py run \
  --profile review \
  --model 'Gemini 3.5 Flash (Medium)' \
  --workspace /absolute/project/path \
  --prompt-file /private/path/task.txt
```

Use `--profile implementation-auto` only after assigning exact file ownership. It enables
Antigravity's accept-edits mode and native sandbox, and runs the worker inside a **detached git
worktree** under the run directory — the workspace itself is never written. The `review` profile
uses plan mode and the native sandbox. Neither profile passes
`--dangerously-skip-permissions` (removed 2026-08-14: with `--sandbox` it is not a hard
boundary — upstream antigravity-cli issue #36); permission handling is Antigravity's own
policy (`~/.gemini/antigravity-cli/settings.json`).

Both profiles run with `--output-format stream-json` and `--disable-slash-commands`. The stderr
status line (and the append-only `jobs.jsonl` ledger beside the state root) carries
`conversation_id`, `provider_status`, `total_tokens`, a defensive `permission_suspect` count,
and — for implementation runs — the worktree path plus `changed_files` measured by
`git status --porcelain`, never taken from the worker's own report. An unchanged worktree is
pruned; a changed one is left in place for the caller to review, land, and then
`git worktree remove`. When the status line has `graph_project_retained: true`, also run
`codebase-memory-mcp cli delete_project --project <graph_project>`.

`--structured` enforces the shipped `schemas/delegate-result.schema.json` on the worker's final
result (`outcome`, `summary`, `claimed_files_changed`, `verification_attempted`,
`remaining_risks`); the parsed object lands in the status line as `structured`, and for
implementation runs the adapter compares the claim against porcelain and surfaces
`claims_match`. Note: the schema REPLACES the free-text final report, so the G3 cwd header is
absent from structured results — `claims_match` is the load-bearing check there.
`--resume-conversation <id>` resumes a prior trajectory through the same hardened argv.

Every run passes `--add-dir <run cwd>`. This is load-bearing, not decoration: measured
2026-08-14 (twice, different roots), headless accept-edits WITHOUT it writes into
Antigravity's own scratch workspace (`~/.gemini/antigravity-cli/scratch/`) while reporting
SUCCESS and claiming verification — the first live `claims_match: false` caught exactly this.

Run `python3 scripts/agy_delegate.py run --help` for optional timeout, state-root, and binary
bindings.

## Boundaries

- The adapter validates the selected model against a fresh `agy models` result.
- Commands use argument lists, never a shell.
- Private run evidence defaults to `~/.codex/state/delegate-to-antigravity`; admission stops at
  192 MiB and the configured absolute ceiling is 240 MiB. The adapter never deletes evidence.
- Antigravity 1.1.4 accepts the print prompt through argv. Do not put secrets in task packets.
- No resume, retry, full-workspace reconciliation, materialization, automatic routing,
  installation, download, monitoring, or Dionysus integration is implemented.
- A successful run is worker evidence, not integration proof. Inspect edits and run project checks.
