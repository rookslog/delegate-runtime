---
name: delegate-to-claude
description: Use when Codex should delegate bounded implementation, review, investigation, or debugging work to Claude Sonnet or Opus through the Claude Code CLI, especially when direct project edits, resumable sessions, structured run logs, or auto-mode permissions are needed.
---

# Delegate to Claude

## Overview

Use Claude as an external worker while Codex retains routing, ownership, integration, and final
verification. This is a user-level **preview MVP**; a canonical installer may replace it.

**REQUIRED SUB-SKILL:** Use Codex `delegate-triage` to decide whether delegation is warranted
and to bound the task packet. Select the Claude model and effort from Claude's canonical routing
sources under `~/.claude/skills/delegate-triage/` (currently
`/Users/rookslog/.claude/skills/delegate-triage/`). Ask each Claude worker to invoke its own
`$delegate-triage` skill before creating descendants.

## Workflow

1. **Route.** Read Claude's canonical
   [`SKILL.md`](/Users/rookslog/.claude/skills/delegate-triage/SKILL.md),
   [`ROUTES.md`](/Users/rookslog/.claude/skills/delegate-triage/ROUTES.md), and non-expired
   [`STATE.md`](/Users/rookslog/.claude/skills/delegate-triage/STATE.md) completely. Resolve
   their relative references from that Claude skill directory. State planned model, effort,
   permission mode, task class, route/W-ID, nearest alternative, and falsifier. Apply explicit
   user and project routing instructions as the more-specific overlay and record deviations from
   the base table.
2. **Packet.** Define objective, non-goals, owned files, allowed effects, required sources,
   authoritative artifact owner, output transport, integration mode, validation, return shape,
   and escalation conditions. Use
   [`references/task-packet.md`](references/task-packet.md).
3. **Isolate.** Give one writer each checkout. Use a dedicated worktree for concurrent or
   potentially overlapping writers. Direct project edits are supported when authorized.
4. **Launch.** Use `scripts/claude_delegate.py run` through a Codex exec session. Choose the
   task boundary explicitly:
   - `--profile readonly-review`: fixes `dontAsk` mode and limits Claude to `Read`, `Grep`,
     `Glob`, and `Skill`. Claude returns its review through structured stream output and cannot
     write the project or run Bash.
   - `acceptEdits`: direct working-directory edits with narrower autonomous command approval.
   - `auto`: direct edits plus classifier-mediated autonomous actions; availability is
     account/model-dependent and repeated blocks can abort print mode.
   Never silently substitute permission modes or models.
5. **Wait.** Let the exec session carry the foreground runner. Poll long Opus work at multi-minute
   intervals; silence alone is not failure.
6. **Recover.** Inspect structured logs and partial artifacts before considering a resume. Resume
   only the same semantic task with `scripts/claude_delegate.py resume`; it reasserts the original
   route and permissions. Read [`references/recovery.md`](references/recovery.md).
7. **Disposition.** Record `accept`, `revise`, `park`, or `reject`; then inspect all edits and run
   fresh project verification. For a materialized review, keep the root record to finding-ID
   deltas, new evidence, disagreements, and integration actions; do not restate the full review.
   Never launch a paid repair/retry without explicit approval.

For a durable read-only review artifact, keep Claude read-only and run `materialize` after a
successful result. The wrapper writes the final response to one path chosen by the orchestrator and
refuses to overwrite by default. Do not grant a wildcard such as “all Markdown”: that would also
authorize unrelated README, plan, policy, and instruction files. A Claude-written artifact is an
advanced route that requires an exact-path `Write`/`Edit` rule, no Bash tool, and a separate output
directory.

Treat the materialized file as the reviewer's authoritative artifact. The root remains responsible
for disposition and verification, but it must not spend another prose artifact translating
accepted findings. If synthesis across multiple reviews is itself the requested deliverable, name
root synthesis before launch and keep each source review intact.

Keep `planned`, `requested`, and `observed` route fields distinct. Structured `modelUsage` is
observation evidence; a requested `--model` is not. Cache read/creation counts are observations,
not promises.

## Quick reference

| Need | Command or rule |
|---|---|
| Preflight | `python3 scripts/claude_delegate.py doctor` |
| New worker | `python3 scripts/claude_delegate.py run ...` |
| Read-only review | add `--profile readonly-review` (do not add `auto`) |
| Check another run | `python3 scripts/claude_delegate.py status RUN_ID` |
| Resume same task | `python3 scripts/claude_delegate.py resume RUN_ID --prompt-file ...` |
| Safe result metadata | `python3 scripts/claude_delegate.py inspect RUN_ID` |
| Show final response | add `--include-result` |
| Write one review artifact | `python3 scripts/claude_delegate.py materialize RUN_ID --output REVIEW.md` |
| CLI details | [`references/cli-operations.md`](references/cli-operations.md) |

## Common mistakes

- Using `auto` for a read-only review or allowing every Markdown file for one review artifact.
- Using `plan` for an implementation worker, then wondering why it did not edit files.
- Assuming `auto` is available for every model/account or bypassing its classifier after a denial.
- Treating `--max-budget-usd` as a hard subscription-usage cap; it is documented for API spend.
- Resuming with a different model, effort, permission mode, directory, or objective.
- Polling every few seconds, killing a silent review, or losing partial JSONL/stderr evidence.
- Letting two writers share a checkout, accepting undeclared edits, or trusting a worker's own
  completion claim without root verification.
- Materializing a full review and then paraphrasing it into a second full-length root disposition.
