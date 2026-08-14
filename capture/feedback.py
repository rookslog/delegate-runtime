#!/usr/bin/env python3
"""§6.4 micro-feedback: close a captured run with a real disposition.

`feedback.py close <run_id> --disposition <enum> [--observed-model M]
    [--rework-actor A] [--rework-count N] [--friction CODE]... [--note "text"]`

- Codes are validated by the intent-writer (registered-member-or-`other` + `_free`
  gating); no vocabulary is minted here (crosswalk amendments are the operator's).
- `--note` is LOCAL-ONLY by construction: the text goes to
  <home>/notes/<run_id>.md and only its sha256 enters the record (`note_hash` lives on
  intent records in the schema, so the note hash rides `validator.outcome_free`-style
  free slots — v1 keeps it simplest: the note file name IS the run_id; the record
  carries nothing. Nothing about the note ever leaves the machine.)
- Writes the run's TERMINAL outcome; the writer enforces one-terminal-per-run, §3a
  pairings, and F-3 observed_model rules — a close that violates them fails loudly.

Store home: $DELEGATE_CAPTURE_HOME or ~/.delegation/v2.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "intent-writer" / "scripts"))

from intent_writer import (  # noqa: E402
    DISPOSITIONS,
    RecordError,
    REWORK_ACTORS,
    load_aliases,
    normalize_model,
    write_record,
)


def _home() -> Path:
    return Path(os.environ.get("DELEGATE_CAPTURE_HOME", "~/.delegation/v2")).expanduser()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    close = sub.add_parser("close")
    close.add_argument("run_id")
    close.add_argument("--disposition", required=True, choices=sorted(DISPOSITIONS))
    close.add_argument("--observed-model", help="model actually observed (alias ok)")
    close.add_argument("--rework-actor", choices=sorted(REWORK_ACTORS))
    close.add_argument("--rework-count", type=int)
    close.add_argument("--friction", action="append", default=[],
                       help="registered friction code (repeatable)")
    close.add_argument("--note", help="LOCAL-ONLY free text; never enters the record")
    args = ap.parse_args(argv)

    home = _home()
    record: dict[str, object] = {
        "kind": "outcome",
        "run_id": args.run_id,
        "terminal": True,
        "disposition": args.disposition,
        "observed_model": None,
    }
    if args.observed_model:
        try:
            record["observed_model"] = {
                "id": normalize_model(args.observed_model, load_aliases(home)),
                # A human-typed assertion carries the weakest existing tier; a
                # dedicated "human" member would be a crosswalk vocabulary
                # amendment (operator's), noted in the projector-rules proposal.
                "identity_source": "ui-label",
                "raw": args.observed_model,
            }
        except RecordError as exc:
            print(f"feedback: {exc}", file=sys.stderr)
            return 1
    if args.rework_actor:
        record["rework_actor"] = args.rework_actor
    if args.rework_count is not None:
        record["rework_count"] = args.rework_count
    if args.friction:
        record["friction_codes"] = args.friction

    try:
        written = write_record(home, record)
    except RecordError as exc:
        print(f"feedback: {exc}", file=sys.stderr)
        return 1

    if args.note:
        notes = home / "notes"
        notes.mkdir(parents=True, exist_ok=True)
        (notes / f"{args.run_id}.md").write_text(args.note + "\n", encoding="utf-8")

    print(written["event_id"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
