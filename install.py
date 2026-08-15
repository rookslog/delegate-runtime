#!/usr/bin/env python3
"""Deploy delegate-runtime's harness skills to a consumer surface (H5 discipline).

`install.py codex`            — deploy each skill's full surface (SKILL.md, README,
                                agents/, references/, schemas/, scripts/; never tests or
                                __pycache__) into `<root>/skills/<name>`, write a
                                sha256 manifest beside them, append a maintenance
                                ledger line.
`install.py codex --check`    — compare the deployment against canon: OK / BEHIND /
                                EXTRA per file, nonzero exit on any BEHIND/MISSING or
                                an unstamped manifest.
Default root: ~/.codex. Hand-copied deployments drifted bidirectionally (measured
2026-08-15: the codex delegate-to-antigravity SKILL.md was stale, while codex-only
delegate-to-claude content was absent from canon) — this installer replaces hand-sync.
Extra files in a deployed skill dir are reported, never deleted (charter row 8).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent
SKILLS = ("delegate-to-antigravity", "delegate-to-claude")
DEPLOYED_TOP = ("SKILL.md", "README.md")
DEPLOYED_DIRS = ("agents", "references", "schemas", "scripts")
MANIFEST_NAME = "delegate-runtime-skills-manifest.json"
LEDGER_NAME = "delegate-runtime-skills-maintenance.jsonl"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def skill_files(skill: str) -> list[Path]:
    base = REPO / skill
    found: list[Path] = []
    for name in DEPLOYED_TOP:
        if (base / name).is_file():
            found.append(base / name)
    for directory in DEPLOYED_DIRS:
        if (base / directory).is_dir():
            found.extend(
                p for p in sorted((base / directory).rglob("*"))
                if p.is_file() and "__pycache__" not in p.parts
            )
    return found


def source_commit() -> str:
    result = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
        capture_output=True, text=True,
    )
    return result.stdout.strip() or "unknown"


def install(root: Path) -> int:
    skills_root = root / "skills"
    manifest: dict[str, str] = {}
    for skill in SKILLS:
        for src in skill_files(skill):
            rel = src.relative_to(REPO)
            dest = skills_root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(src.read_bytes())
            manifest[str(rel)] = sha256(src)
    stamp = {
        "v": 1, "source_commit": source_commit(),
        "generated": datetime.now(timezone.utc).isoformat(), "files": manifest,
    }
    (skills_root / MANIFEST_NAME).write_text(
        json.dumps(stamp, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    with (skills_root / LEDGER_NAME).open("a", encoding="utf-8") as ledger:
        ledger.write(json.dumps({
            "ts": stamp["generated"], "action": "install",
            "source_commit": stamp["source_commit"], "files": len(manifest),
        }, sort_keys=True) + "\n")
    print(f"deployed {len(manifest)} files @ {stamp['source_commit']} -> {skills_root}")
    return 0


def check(root: Path) -> int:
    skills_root = root / "skills"
    manifest_path = skills_root / MANIFEST_NAME
    if not manifest_path.is_file():
        print("FAIL: no deployment manifest — run install first")
        return 1
    stamped = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    counts = {"OK": 0, "BEHIND": 0, "MISSING": 0, "EXTRA": 0}
    canon_now: dict[str, str] = {}
    for skill in SKILLS:
        for src in skill_files(skill):
            canon_now[str(src.relative_to(REPO))] = sha256(src)
    for rel, canon_hash in sorted(canon_now.items()):
        deployed = skills_root / rel
        if not deployed.is_file():
            counts["MISSING"] += 1
            print(f"{'MISSING':8} {rel}")
        elif sha256(deployed) != canon_hash:
            counts["BEHIND"] += 1
            print(f"{'BEHIND':8} {rel}")
        else:
            counts["OK"] += 1
    for skill in SKILLS:
        deployed_dir = skills_root / skill
        if not deployed_dir.is_dir():
            continue
        for p in sorted(deployed_dir.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.name.endswith(".pyc"):
                continue
            rel = str(p.relative_to(skills_root))
            if rel not in canon_now and "/tests/" not in f"/{rel}":
                counts["EXTRA"] += 1
                print(f"{'EXTRA':8} {rel}  (not canon-owned; never deleted — charter row 8)")
    verdict = "OK" if not counts["BEHIND"] and not counts["MISSING"] else "FAIL"
    print(f"skills deployment: ok {counts['OK']} · behind {counts['BEHIND']} · "
          f"missing {counts['MISSING']} · extra {counts['EXTRA']} · {verdict}")
    _ = stamped  # the stamp is provenance; canon is the comparison baseline
    return 0 if verdict == "OK" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", choices=("codex",))
    parser.add_argument("--root", default=str(Path.home() / ".codex"))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).expanduser()
    return check(root) if args.check else install(root)


if __name__ == "__main__":
    raise SystemExit(main())
