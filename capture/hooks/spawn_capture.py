#!/usr/bin/env python3
"""P2 passive capture: PostToolUse (Agent|Task) → one v2 intent + one non-terminal outcome.

Fail-open by construction: every path exits 0 with no stdout; a broken capture layer must
never break a tool call (same discipline as the obs hooks). Field semantics: the honesty
table in ../SPEC.md — nothing is asserted the payload does not carry.

Payload contract (corroborated by the obs layer's spawn hook, PR-1/PR-2):
  stdin: {tool_name, tool_input:{subagent_type, model?, prompt|description}, tool_use_id,
          session_id, tool_response:{agentType, resolvedModel?, usage?{...}}}

Store home: $DELEGATE_CAPTURE_HOME or ~/.delegation/v2 (the native intent-writer home).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "intent-writer" / "scripts"))


def _home() -> Path:
    return Path(os.environ.get("DELEGATE_CAPTURE_HOME", "~/.delegation/v2")).expanduser()


def _roster_contract(subagent_type: str) -> dict[str, object] | None:
    """Mechanically derive harness_contract from the resolved pin file, if any."""
    pin = Path.home() / ".claude" / "agents" / f"{subagent_type}.md"
    if not pin.is_file():
        return None
    data = pin.read_bytes()
    text = data.decode("utf-8", errors="replace")
    read_only = ("Write" not in text) or ("All tools except" in text and "Write" in text)
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "label": subagent_type,
        # A spawn wires no gate and no claim-tagging by itself; tool_profile is a
        # coarse read of the pin's tools line (ro iff Write appears excluded).
        "features": {"review_gate": False, "claim_tagging": False,
                     "tool_profile": "ro" if read_only else "rw"},
    }


def capture(stdin: dict[str, object]) -> None:
    from intent_writer import RecordError, load_aliases, normalize_model, write_record

    tool_input = stdin.get("tool_input")
    if not isinstance(tool_input, dict):
        return
    run_id = str(stdin.get("tool_use_id") or "")
    if not run_id:
        return
    subagent_type = str(tool_input.get("subagent_type") or "general-purpose")
    home = _home()

    model_param = tool_input.get("model")
    requested_model: object = None
    if model_param:
        try:
            requested_model = {
                "id": normalize_model(str(model_param), load_aliases(home)),
                "raw": str(model_param),
            }
        except RecordError:
            requested_model = None  # alias unknown: stated as no-normalized-request

    contract = _roster_contract(subagent_type)
    prompt = str(tool_input.get("prompt") or tool_input.get("description") or "")
    if contract is None:
        contract = {
            "sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "label": "generic-prompt",
            "features": {"review_gate": False, "claim_tagging": False, "tool_profile": "rw"},
        }

    intent: dict[str, object] = {
        "kind": "intent",
        "run_id": run_id,
        "session_id": str(stdin.get("session_id") or "unknown-session"),
        "task_class": {
            "class": None,
            "class_free": os.environ.get("DELEGATE_TASK_CLASS") or subagent_type,
        },
        "requested_model": requested_model,
        # Not expressible per-call on the Agent tool (STATE platform-no-per-call-effort).
        "requested_effort": "session-inherited",
        "surface": "pin" if contract["label"] == subagent_type else "generic",
        "harness_contract": contract,
    }
    write_record(home, intent)

    response = stdin.get("tool_response")
    if not isinstance(response, dict):
        return
    resolved = response.get("resolvedModel")
    if not resolved:
        return  # no observable model ⇒ no outcome record; the run stays open, honestly
    try:
        observed = {"id": normalize_model(str(resolved), load_aliases(home)),
                    "identity_source": "api", "raw": str(resolved)}
    except RecordError:
        return
    outcome: dict[str, object] = {
        "kind": "outcome",
        "run_id": run_id,
        # NON-terminal by spec decision: the hook is the least-informed writer and
        # must not spend the run's single terminal slot; feedback close (or the
        # driver) closes with a real disposition.
        "terminal": False,
        "disposition": "completed-unknown",
        "observed_model": observed,
    }
    usage = response.get("usage")
    if isinstance(usage, dict):
        tokens = {
            "in": usage.get("input_tokens"),
            "out": usage.get("output_tokens"),
            "cache_r": usage.get("cache_read_input_tokens"),
            "cache_w": usage.get("cache_creation_input_tokens"),
        }
        if any(v is not None for v in tokens.values()):
            outcome["tokens"] = tokens
    write_record(home, outcome)


def main() -> int:
    try:
        stdin = json.load(sys.stdin)
        if isinstance(stdin, dict) and str(stdin.get("tool_name")) in ("Agent", "Task"):
            capture(stdin)
    except Exception:
        pass  # fail-open: capture must never break a tool call
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
