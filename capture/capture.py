#!/usr/bin/env python3
"""H5 maintenance surface: install/uninstall the P2 passive-capture hook.

`capture.py install`   — idempotently add the PostToolUse (Agent|Task) hook entry to
                         ~/.claude/settings.json; back up the prior bytes beside the
                         store; stamp an install record (version, source commit).
`capture.py uninstall` — remove exactly the entry install added; store untouched.
`capture.py status`    — report installed/not + store home + record count.

Repair/migration records are part of the surface (H5): every install/uninstall appends a
line to <home>/capture-maintenance.jsonl.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "capture" / "hooks" / "spawn_capture.py"
SETTINGS = Path.home() / ".claude" / "settings.json"
MATCHER = "Agent|Task"


def _home() -> Path:
    return Path(os.environ.get("DELEGATE_CAPTURE_HOME", "~/.delegation/v2")).expanduser()


def _entry() -> dict[str, object]:
    return {
        "matcher": MATCHER,
        "hooks": [{"type": "command", "command": f'python3 -B "{HOOK}"', "timeout": 10}],
    }


def _maintenance(action: str, detail: str) -> None:
    home = _home()
    home.mkdir(parents=True, exist_ok=True)
    line = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "detail": detail,
        "source_commit": subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip() or "unknown",
    }
    with (home / "capture-maintenance.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(line, sort_keys=True) + "\n")


def _installed(settings: dict) -> bool:
    for group in settings.get("hooks", {}).get("PostToolUse", []):
        for hook in group.get("hooks", []):
            if str(HOOK) in str(hook.get("command", "")):
                return True
    return False


def install() -> int:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    if _installed(settings):
        print("already installed")
        return 0
    backup = _home() / f"settings-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}.json"
    _home().mkdir(parents=True, exist_ok=True)
    backup.write_bytes(SETTINGS.read_bytes())
    settings.setdefault("hooks", {}).setdefault("PostToolUse", []).append(_entry())
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    _maintenance("install", f"backup={backup.name}")
    print(f"installed (backup: {backup})")
    return 0


def uninstall() -> int:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    groups = settings.get("hooks", {}).get("PostToolUse", [])
    kept = [g for g in groups
            if not any(str(HOOK) in str(h.get("command", "")) for h in g.get("hooks", []))]
    if len(kept) == len(groups):
        print("not installed")
        return 0
    settings["hooks"]["PostToolUse"] = kept
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    _maintenance("uninstall", "hook entry removed; store untouched")
    print("uninstalled (store untouched)")
    return 0


def status() -> int:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    home = _home()
    count = 0
    for path in home.glob("intents-*.jsonl"):
        count += sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())
    print(json.dumps({"installed": _installed(settings), "home": str(home),
                      "records": count}, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    verbs = {"install": install, "uninstall": uninstall, "status": status}
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in verbs:
        print(f"usage: capture.py {{{'|'.join(verbs)}}}", file=sys.stderr)
        return 2
    return verbs[args[0]]()


if __name__ == "__main__":
    raise SystemExit(main())
