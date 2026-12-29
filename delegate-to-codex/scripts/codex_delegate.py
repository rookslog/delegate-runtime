#!/usr/bin/env python3
"""Metered dispatcher for headless codex-exec lanes.

Closes the gap recorded in signals obs-20260822T051404-646b3d /
obs-20260822T051404-12a4b4: `codex exec` runs (especially --ephemeral) bypass
~/.codex/logs_2.sqlite and leave no per-lane token splits, so headless lanes
were unmetered and unpriceable. This wrapper always runs codex with --json,
sums the turn.completed usage events itself, prices them against a local
stamped price table, and appends one row per lane to an append-only
jobs.jsonl ledger — mirroring the delegate-to-antigravity adapter's surface.

Usage:
  codex_delegate.py run --model gpt-5.6-luna --effort max \
      --prompt-file lane.txt --cd /data/corpus --out report.md \
      [--sandbox read-only] [--timeout 1800] [--tag wave-name/slug] \
      [--ephemeral] [--ledger PATH] [--prices PATH]

Result JSON on stdout; the same row lands in the ledger. Cost is an
API-cost-equivalent estimate (priced_as_of stamped per row), distinct from
plan-credit burn, which has no local surface.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

STATE_ROOT = Path(os.environ.get("CODEX_DELEGATE_STATE", "~/.codex/state/delegate-to-codex")).expanduser()
DEFAULT_PRICES = Path(__file__).resolve().parent.parent / "prices.json"
USAGE_KEYS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)


def load_prices(path: Path) -> dict:
    with open(path) as fh:
        return json.load(fh)


def price_usage(usage: dict[str, int], model: str, prices: dict) -> dict:
    """API-cost-equivalent estimate. Unknown model -> cost null with reason."""
    rates = prices.get("models", {}).get(model)
    if rates is None:
        return {"cost_usd": None, "cost_note": f"no rate for model {model!r} in price table"}
    fresh = usage.get("input_tokens", 0) - usage.get("cached_input_tokens", 0)
    cost = (
        fresh / 1e6 * rates["input"]
        + usage.get("cached_input_tokens", 0) / 1e6 * rates["cached_input"]
        + usage.get("output_tokens", 0) / 1e6 * rates["output"]
    )
    return {"cost_usd": round(cost, 6), "priced_as_of": prices.get("priced_as_of")}


def append_ledger(ledger: Path, row: dict) -> None:
    ledger.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.fchmod(fd, 0o600)  # the mode above applies only when the file is created
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n")


def command_run(args: argparse.Namespace) -> int:
    prices = load_prices(Path(args.prices))
    prompt = Path(args.prompt_file).read_text() if args.prompt_file else args.prompt
    if not prompt:
        print("error: provide --prompt-file or --prompt", file=sys.stderr)
        return 2

    cmd = [
        "codex", "exec",
        "-m", args.model,
        "-c", f"model_reasoning_effort={args.effort}",
        "--json",
        "--sandbox", args.sandbox,
        "--skip-git-repo-check",
    ]
    if args.cd:
        cmd += ["-C", args.cd]
    if args.ephemeral:
        cmd.append("--ephemeral")
    if args.out:
        cmd += ["-o", args.out]
    cmd.append("-")  # prompt goes through stdin: no option parsing, not visible in ps

    usage: dict[str, int] = {k: 0 for k in USAGE_KEYS}
    turns = 0
    thread_id = None
    started = time.time()
    timed_out = False
    stderr_tail: list[str] = []

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    try:
        out, err = proc.communicate(prompt, timeout=args.timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        timed_out = True
    stderr_tail = err.strip().splitlines()[-3:] if err else []

    for line in out.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        etype = event.get("type")
        if etype == "thread.started":
            thread_id = event.get("thread_id")
        elif etype == "turn.completed":
            turns += 1
            for key, value in (event.get("usage") or {}).items():
                if key in usage:
                    usage[key] += value or 0

    total = usage["input_tokens"] + usage["output_tokens"]
    row = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tag": args.tag,
        "model": args.model,
        "effort": args.effort,
        "sandbox": args.sandbox,
        "cd": args.cd,
        "thread_id": thread_id,
        "turns": turns,
        "duration_s": round(time.time() - started, 1),
        "exit": proc.returncode,
        "timed_out": timed_out,
        "usage": usage,
        "total_tokens": total,
        **price_usage(usage, args.model, prices),
    }
    if row["exit"] != 0 or timed_out:
        row["stderr_tail"] = stderr_tail
    if turns == 0:
        # A lane that emitted no turn.completed produced no metering — say so
        # rather than letting a zero row read as a free run.
        row["metering_note"] = "no turn.completed events captured; usage incomplete"

    append_ledger(Path(args.ledger), row)
    print(json.dumps(row, separators=(",", ":"), ensure_ascii=False))
    return 0 if row["exit"] == 0 and not timed_out else 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run one metered codex-exec lane")
    run.add_argument("--model", required=True)
    run.add_argument("--effort", required=True,
                     choices=["none", "minimal", "low", "medium", "high", "xhigh", "max"])
    run.add_argument("--prompt-file")
    run.add_argument("--prompt")
    run.add_argument("--cd", help="working root handed to the agent (-C)")
    run.add_argument("--sandbox", default="read-only",
                     choices=["read-only", "workspace-write", "danger-full-access"])
    run.add_argument("--out", help="file for the agent's final message (-o)")
    run.add_argument("--timeout", type=int, default=1800)
    run.add_argument("--tag", default="", help="wave/lane tag recorded in the ledger row")
    run.add_argument("--ephemeral", action="store_true", default=True,
                     help="pass --ephemeral (default: on; the ledger is the durable record)")
    run.add_argument("--no-ephemeral", dest="ephemeral", action="store_false")
    run.add_argument("--ledger", default=str(STATE_ROOT / "jobs.jsonl"))
    run.add_argument("--prices", default=str(DEFAULT_PRICES))
    run.set_defaults(func=command_run)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
