# delegate-to-codex — metered headless codex lanes

Every `codex exec` lane dispatched through this adapter is metered and priced
at dispatch time. Why it exists: headless codex runs bypass
`~/.codex/logs_2.sqlite` (whose per-turn token spans cover only
daemon/interactive threads), and `--ephemeral` leaves no session rollouts —
so a 43-lane wave on 2026-08-21/22 was retroactively unpriceable (signals
`obs-20260822T051404-646b3d`, `obs-20260822T051404-12a4b4`).

```bash
python3 scripts/codex_delegate.py run \
  --model gpt-5.6-luna --effort max \
  --prompt-file lane.txt --cd /data/corpus --out report.md \
  --tag mywave/volume-slug
```

What one run does:

1. Invokes `codex exec --json` (always), sandbox `read-only` by default.
2. Sums every `turn.completed` usage event: input / cached_input /
   cache_write / output / reasoning splits.
3. Prices them from [`prices.json`](prices.json) — a local table stamped
   `priced_as_of`; unknown model → `cost_usd: null` with a reason, never a
   silent zero. The figure is an **API-cost-equivalent estimate**, not
   plan-credit burn (which has no local surface; the vendor app is credit
   ground truth).
4. Appends one row to `~/.codex/state/delegate-to-codex/jobs.jsonl`
   (append-only, 0600) and prints the same row to stdout.

Rows carry `tag`, model, effort, thread_id, turns, duration, exit,
timed_out, and `metering_note` when no usage events were captured (a lane
with zero turns is *unmetered*, not free — the row says so).

Keep `prices.json` fresh: re-check the sheet on any vendor pricing
announcement and bump `priced_as_of`.
