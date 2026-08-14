# capture — the P2 install-time passive writer (spec)

**Status: IMPLEMENTED + INSTALLED 2026-08-14, same run** (`hooks/spawn_capture.py`,
`feedback.py`, `capture.py`; 5 tests; hook live in `~/.claude/settings.json` with backup —
registers at next session start). One field deviation from the table below, found at
build time: feedback's human-typed `--observed-model` carries `identity_source: ui-label`
(the weakest existing tier) — a dedicated `human` member is a crosswalk vocabulary
question, queued with the projector-rules ratification.
Lane: passive-first P2 (ratified 2026-07-31) — close the measured passivity gap (no hook
writes v2 records today) for an ordinary Claude Code user, plus the §6.4 micro-feedback
affordance. Build home: this repo (D-1). The E-1/§9 gate stands: if a user's own rollup
does not improve their routing at n=1, the sharing layer is not built.

## Architecture

Two pieces, both thin wrappers over the shipped `intent-writer`:

1. **`capture/hooks/spawn_capture.py`** — a fail-open Claude Code `PostToolUse` hook
   (matcher `Agent|Task`) that writes one v2 **intent** record per spawn at spawn time,
   and a **`SubagentStop`/completion** path that writes the paired **outcome**. Uses the
   intent-writer CLI (`record-intent` / `record-outcome`) — never its own JSONL — so every
   store invariant (locking, uniqueness, fail-closed validation) is inherited, not
   re-implemented.
2. **`capture/feedback.py`** — the §6.4 micro-feedback CLI: amend the latest (or named)
   outcome with **enumerated codes only** from the registered friction/confounder
   vocabulary, plus an optional free-text note that is stored as a LOCAL file and
   referenced by `note_hash` — the note itself never enters the record and never leaves
   the machine, by construction (W3's consent screen stays honest).

## Field honesty table (intent) — what a spawn-time hook can actually attest

| field | source | honesty note |
|---|---|---|
| `run_id` | tool_use id (or caller-supplied via env) | mechanical |
| `session_id` | hook payload session id | mechanical |
| `spawn_ordinal` | writer-derived (existing scan) | mechanical |
| `task_class` | `class: null`, `class_free:` the spawn's `subagent_type` (fallback: first line of description, ≤64 chars) | DERIVED label, honest as class_free; a task-class the driver states explicitly (env override) wins |
| `requested_model` | tool input `model` param; absent ⇒ null + `session_inherited_model` semantics | mechanical — the hook SEES whether a model was requested, which the S2 probe could not |
| `requested_effort` | not expressible per-call on the Agent tool ⇒ `session-inherited` | states the platform fact (STATE `platform-no-per-call-effort`) |
| `surface` | `pin` when subagent_type resolves to a roster file; `generic` otherwise | mechanical from the roster dir listing |
| `harness_contract` | pin spawns: sha256 of the resolved `agents/<type>.md` + label = type + features derived from frontmatter/tools (`tool_profile: ro` iff no Write/Edit/NotebookEdit; `review_gate`/`claim_tagging`: false — a spawn wires no gate by itself); generic spawns: sha256 of the delegation prompt + label `generic-prompt` | every value mechanically derived from bytes the hook reads; nothing asserted it cannot see |
| `attestation` | `driver-attested` (the writer's tier) | the hook writes from the spawn payload in the driver's own trust domain — no parse step, no artifact reconstruction; this is NOT the S2 stop-hook case (which parses transcripts and earned `platform-derived` with its measured error rate) |

## Outcome capture — the honest ceiling

At `SubagentStop` the hook knows completion, tokens (when reported), and the observed
model id from the completion attachment — it does NOT know acceptance. **Decision: the
hook writes `disposition: completed-unknown` as NON-terminal** (`terminal: false`),
with `observed_model` from the attachment (`identity_source: api`) and tokens when
present. Rationale: acceptance is the driver's or user's to assert, one terminal per run
is a store invariant, and a terminal `completed-unknown` would spend the run's single
terminal slot on the least-informed writer. The terminal slot stays open for
`feedback close` (or the driver) to close with a real disposition; unclosed runs read as
`open` in rollup — the honest state of an unassessed spawn. This deliberately deviates
from the S2 stop-hook precedent (terminal completed-unknown), because S2 had no feedback
verb behind it.

## §6.4 feedback affordance (`feedback.py`)

- `feedback close <run_id> --disposition <enum> [--rework-actor …] [--friction CODE]...
  [--note "text"]` — writes the terminal outcome; codes validated against the REGISTERED
  vocabularies (the writer already enforces registered-member-or-`other` + `_free`
  gating); `--note` writes `~/.delegation/notes/<run_id>.md` locally and stamps only its
  sha256 into `note_hash`.
- No new vocabulary is minted here; an unlisted reason is `other` + local note. Vocabulary
  growth goes through the crosswalk (operator, charter row 6).

## H5 maintenance clause (part of the surface, not externalized)

- `capture install` / `capture uninstall` manage the hook entry in
  `~/.claude/settings.json` idempotently, back up the prior settings bytes beside the
  store, and stamp an install record (version, source commit) into the store home.
- The rollup version consumed by `feedback`/reports is stamped in output (`v` + source
  commit) — repair/migration records live with the store, per H5.

## Non-goals (this increment)

Codex-side capture (S3 already captures natively; the projector bridges it); any network
egress; any consent/sharing surface (C-5's); task-class inference beyond the stated
class_free rule; retroactive capture of pre-install spawns.

## Acceptance (E-1-facing)

1. Fresh install → next Agent spawn produces a validating intent record with zero user
   action; suite-covered.
2. `feedback close` produces the terminal outcome; the user's own `rollup` then shows the
   cell — the n=1 routing-improvement hypothesis becomes testable, which is what §9 E-1
   judges.
3. Uninstall leaves no hook entry and the store intact.
