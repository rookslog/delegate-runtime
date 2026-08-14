#!/usr/bin/env python3
"""S3→v2 projector: the Codex telemetry/orchestration-learning ledger, projected into v2 records.

Implements the crosswalk's ratified projector rules (v0.2.4) plus the FILED intent-side
rules (2026-08-14 projector-rules proposal, delegate-policy — surface omitted, riders
deferred). Projected records are `projection: projected-v1` / `attestation:
self-reported`; the rollup holds them below the attestation floor, so nothing here can
become decision-grade on its own.

A projected store is a DERIVED artifact: deterministic from the source ledger (event ids
are minted from the source event ids, timestamps carried verbatim), regenerated whole
into an empty/owned directory — never appended to, never mixed with a native store.

Usage:
  python3 s3_projector.py --source ~/.codex/telemetry/orchestration-learning/events.jsonl \
      --out /path/to/projected-home [--origin s3-orchestration-learning]

Prints a JSON report: counts projected, and every loss taken (unmapped efforts,
unresolvable model aliases, unjoined outcomes, duplicate run_ids) — losses are stated,
never silent.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from intent_writer import (  # noqa: E402
    EFFORTS,
    RecordError,
    V,
    load_aliases,
    normalize_model,
    store_path,
    validate_record,
)

PROJECTED_ATTESTATION = "self-reported"
PROJECTED_PROJECTION = "projected-v1"
DEFAULT_ORIGIN = "s3-orchestration-learning"

# Crosswalk §3a (v0.2.4): the full S3 disposition mapping — 19 recorded values plus the
# two live values (`error`, `blocked`) that are already v2 enum members verbatim.
# Each entry: (v2 disposition, terminal, rework_actor or None).
S3_DISPOSITION_MAP: dict[str, tuple[str, bool, str | None]] = {
    "accept": ("accepted", True, "none"),
    "revise": ("accepted-after-rework", False, "unknown"),  # non-terminal interim state
    "accept-after-revision": ("accepted-after-rework", True, "delegate"),
    "accepted-after-revision": ("accepted-after-rework", True, "delegate"),
    "accept-with-revision": ("accepted-after-rework", True, "delegate"),
    "accept-after-two-revisions": ("accepted-after-rework", True, "delegate"),
    "accept-with-root-revision": ("accepted-after-rework", True, "root"),
    "accept-after-root-revision": ("accepted-after-rework", True, "root"),
    "park": ("parked", False, "none"),
    "reject": ("rejected", True, "none"),
    "reject-interrupted": ("interrupted", True, "none"),
    "aborted-user-intervention": ("interrupted", True, "none"),
    # v0.2.4 additions: none of the five asserts a revision occurred.
    "accept-after-review": ("accepted", True, "none"),
    "accept-with-qualification": ("accepted", True, "none"),
    "accept-with-contract-exception": ("accepted", True, "none"),
    "accept-with-visible-evidence-role-qualification": ("accepted", True, "none"),
    "accept-counterframe": ("accepted", True, "none"),
    # Direct enum members observed live (not in the dated §3a table):
    "error": ("error", True, None),
    "blocked": ("blocked", True, None),
}

# Efforts that are v2 enum members project verbatim; inherited-* collapse to
# session-inherited (same concept: no own tier requested). Anything else — the
# S3 vocabulary is open — degrades to "unknown" and is counted as a loss.
S3_EFFORT_MAP = {
    "inherited": "session-inherited",
    "root-inherited": "session-inherited",
}

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def deterministic_ulid(ts_ms: int, seed: str) -> str:
    """A valid ULID whose entropy is a hash of the source event id: re-running the
    projector re-mints the same id, so a projected store never duplicates."""
    out = []
    value = ts_ms
    for _ in range(10):
        out.append(_CROCKFORD[value & 31])
        value >>= 5
    time_part = "".join(reversed(out))
    entropy = int.from_bytes(hashlib.sha256(seed.encode()).digest()[:10], "big")
    out = []
    for _ in range(16):
        out.append(_CROCKFORD[entropy & 31])
        entropy >>= 5
    return time_part + "".join(reversed(out))


def _ts_ms(ts: str) -> int:
    from datetime import datetime

    return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)


def project(source: Path, origin: str) -> tuple[list[dict[str, object]], dict[str, object]]:
    events = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    aliases = load_aliases()
    losses: dict[str, collections.Counter] = {
        "effort_degraded": collections.Counter(),
        "model_unresolved": collections.Counter(),
        "disposition_unmapped": collections.Counter(),
        "duplicate_run_id": collections.Counter(),
        "unjoined_outcome": collections.Counter(),
        "duplicate_terminal": collections.Counter(),
    }

    intents: list[dict[str, object]] = []
    seen_runs: set[str] = set()
    route_planned = sorted(
        (e for e in events if e.get("event_type") == "route_planned"), key=lambda e: e["ts"]
    )
    for ordinal, event in enumerate(route_planned):
        run_id = event["run_id"]
        if run_id in seen_runs:
            # SC-4 uniqueness violated at the source; keep-first, state the loss.
            losses["duplicate_run_id"][run_id] += 1
            continue
        seen_runs.add(run_id)
        effort_raw = str(event.get("requested_effort") or "unknown")
        effort = S3_EFFORT_MAP.get(effort_raw, effort_raw)
        if effort not in EFFORTS:
            losses["effort_degraded"][effort_raw] += 1
            effort = "unknown"
        model_raw = event.get("requested_model")
        requested_model: object = None
        if model_raw:
            try:
                requested_model = {"id": normalize_model(model_raw, aliases), "raw": str(model_raw)}
            except RecordError:
                losses["model_unresolved"][str(model_raw)] += 1
        intents.append(
            {
                "v": V,
                "kind": "intent",
                "event_id": deterministic_ulid(_ts_ms(event["ts"]), event["event_id"]),
                "ts": event["ts"],
                "origin": origin,
                "run_id": run_id,
                "attestation": PROJECTED_ATTESTATION,
                "projection": PROJECTED_PROJECTION,
                "spawn_ordinal": ordinal,  # derived: ts order within origin (no session in S3)
                "task_class": {"class": None, "class_free": str(event["task_class"])},
                "requested_model": requested_model,
                "requested_effort": effort,
            }
        )

    outcomes: list[dict[str, object]] = []
    by_run: dict[str, list[dict[str, object]]] = collections.defaultdict(list)
    for event in sorted(
        (e for e in events if e.get("event_type") == "disposition"), key=lambda e: e["ts"]
    ):
        if event["run_id"] not in seen_runs:
            losses["unjoined_outcome"][event["run_id"]] += 1
            continue
        by_run[event["run_id"]].append(event)
    for run_id, run_events in by_run.items():
        mapped_events = []
        for event in run_events:
            mapped = S3_DISPOSITION_MAP.get(str(event.get("disposition")))
            if mapped is None:
                losses["disposition_unmapped"][str(event.get("disposition"))] += 1
                continue
            mapped_events.append((event, mapped))
        # One terminal per run (crosswalk §3): the LAST terminal-mapped S3 disposition
        # is the run's terminal outcome; earlier terminal-mapped ones cannot be demoted
        # (§3a binds terminal for accepted/rejected/interrupted) so they are dropped
        # as a stated loss, never silently.
        terminal_indexes = [i for i, (_, m) in enumerate(mapped_events) if m[1]]
        keep_terminal = terminal_indexes[-1] if terminal_indexes else None
        ordinal = 0
        for i, (event, (disposition, terminal, rework_actor)) in enumerate(mapped_events):
            if terminal and i != keep_terminal:
                losses["duplicate_terminal"][run_id] += 1
                continue
            record: dict[str, object] = {
                "v": V,
                "kind": "outcome",
                "event_id": deterministic_ulid(_ts_ms(event["ts"]), event["event_id"]),
                "ts": event["ts"],
                "origin": origin,
                "run_id": run_id,
                "attestation": PROJECTED_ATTESTATION,
                "projection": PROJECTED_PROJECTION,
                "outcome_ordinal": ordinal,
                "terminal": terminal,
                "disposition": disposition,
                # v0.2.4 F1 projector rule: S3 None/"unknown" → the literal binding
                # "unknown", identity_source omitted, never a null value.
                "observed_model": {"id": "unknown"},
            }
            ordinal += 1
            if rework_actor is not None:
                record["rework_actor"] = rework_actor
            if isinstance(event.get("rework_count"), int):
                record["rework_count"] = event["rework_count"]
            outcomes.append(record)

    records = intents + outcomes
    for record in records:
        validate_record(record)  # fail-closed: a projector bug must not write a bad store

    report = {
        "source_events": len(events),
        "intents": len(intents),
        "outcomes": len(outcomes),
        "losses": {name: dict(counter) for name, counter in losses.items() if counter},
    }
    return records, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path, help="projected store home (derived artifact, regenerated whole)")
    ap.add_argument("--origin", default=DEFAULT_ORIGIN)
    args = ap.parse_args(argv)

    if not args.source.is_file():
        print(f"s3_projector: source not found: {args.source}", file=sys.stderr)
        return 1
    try:
        records, report = project(args.source, args.origin)
    except (RecordError, KeyError, json.JSONDecodeError) as exc:
        print(f"s3_projector: {exc}", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    stale = sorted(args.out.glob("*.jsonl"))
    by_file: dict[Path, list[dict[str, object]]] = collections.defaultdict(list)
    for record in records:
        by_file[store_path(args.out, str(record["ts"]))].append(record)
    for path in stale:
        path.unlink()  # derived artifact: regenerated whole
    for path, chunk in sorted(by_file.items()):
        with path.open("w", encoding="utf-8") as stream:
            for record in chunk:
                stream.write(json.dumps(record, sort_keys=True) + "\n")
    report["store_files"] = len(by_file)
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
