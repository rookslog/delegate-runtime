# Claude CLI operations

## Contents

1. Launch surfaces
2. Permission modes
3. Sessions and resume
4. Logs, usage, and cache evidence
5. Background agents and worktrees

## Launch surfaces

The preview wrapper runs `claude -p` synchronously and lets the Codex exec tool provide the outer
process/session handle. This preserves a local JSONL stream and stderr log while still allowing
Codex to yield and poll.

The wrapper pins `--model`, `--effort`, `--permission-mode`, `--session-id`, `--name`,
`--output-format stream-json`, `--verbose`, and `--include-hook-events`. It accepts optional
`--max-turns`, `--max-budget-usd`, `--add-dir`, denied tools, and an explicit built-in tool set.

In locally observed Claude Code 2.1.214, `--max-turns` is accepted by the binary and documented in
the current official CLI reference but omitted from local top-level `--help`. Treat it as
version-sensitive and as an agentic-turn control, not a hard wall-clock or subscription-spend cap.

Use the raw CLI only when the wrapper lacks a required current feature. Run `claude --help` first;
the CLI is versioned and flags can change.

## Permission modes

| Mode | Use |
|---|---|
| `plan` | Read-only investigation or stdout review. |
| `acceptEdits` | Direct project edits; common filesystem changes are approved inside the working directory. |
| `auto` | Direct edits and autonomous actions mediated by the auto-mode classifier. |
| `dontAsk` | Non-interactive allowlist: unmatched tools are denied rather than prompting. |
| `manual` | Ask for approvals; usually unsuitable for unattended `-p`. |

### Read-only review profile

Use `--profile readonly-review` for unattended review. The wrapper pins:

- permission mode: `dontAsk`;
- available built-in tools: `Read,Grep,Glob,Skill`;
- output: the structured JSONL stream and final result event;
- excluded capabilities: Bash, Edit, Write, NotebookEdit, web tools, and implementation agents.

This is stricter and more auditable than using `auto` or relying only on a prompt that says “do not
edit.” `plan` is also a reasonable interactive exploration mode, but the fixed profile makes the
non-interactive tool boundary explicit.

To create a durable Markdown review, run `materialize RUN_ID --output <exact-path>` after the
review succeeds. This is a deterministic wrapper operation, not a Claude tool call. It rejects
failed or truncated runs, symlink targets, and existing output unless `--overwrite` is explicit.

Claude Code also supports path-scoped permission rules with `Tool(specifier)` syntax. If Claude
must author the file directly, use `dontAsk`, expose no Bash tool, and allow `Write`/`Edit` only for
one exact artifact in a separate output directory. Do not use `*.md`: extension scope is not
ownership scope. Because `--add-dir` makes a directory eligible for both reads and edits under the
active mode, pair it with restricted tools and exact rules rather than treating it as read-only.

`auto` is a research preview with account/model/provider eligibility requirements. It can protect
configuration paths even when they are under the working directory. In print mode, repeated
classifier blocks abort because there is no interactive approval. Report the failure; do not
bypass it or silently rerun with another mode.

Official references:

- <https://code.claude.com/docs/en/permission-modes>
- <https://code.claude.com/docs/en/permissions>
- <https://code.claude.com/docs/en/auto-mode-config>
- <https://code.claude.com/docs/en/cli-reference>

## Sessions and resume

Start with a stable UUID via `--session-id`. Resume with `--resume <session-id>` and reassert the
same model, effort, permission mode, working directory, added directories, and denied tools. Use
`--fork-session` only when intentionally branching history; record the new lineage.

Resume only the same semantic task. A changed objective or trust boundary needs a new session and
packet. Do not use a paid resume merely to reformat a useful result.

## Logs, usage, and cache evidence

`stream-json` result events can expose session ID, termination subtype, errors, turn counts, usage,
cost estimates, and `modelUsage`. Treat only those runtime fields as observed provenance.

Prompt caching matches an exact stable prefix. Resume and stable model/settings/context preserve
eligibility, while model, tool, permission, skill, or system-prompt changes can invalidate it.
Report `cache_read_input_tokens` and `cache_creation_input_tokens` when present. Zero means cold;
missing means unknown.

Official reference: <https://code.claude.com/docs/en/prompt-caching>.

## Background agents and worktrees

Claude also supports `--background`, `claude agents --json --all`, and `--worktree`. Prefer the
foreground wrapper for auditable Codex-launched work. Use native background agents when the user
wants Claude's agent view; do not assume `claude agents --json` includes the final report.

Use one worktree per concurrent writer. Worktrees isolate checkouts but do not authorize commits,
pushes, merges, deletion, or unrelated changes.

Official references:

- <https://code.claude.com/docs/en/agents>
- <https://code.claude.com/docs/en/worktrees>
