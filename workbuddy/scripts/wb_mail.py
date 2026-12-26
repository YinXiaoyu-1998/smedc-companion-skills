#!/usr/bin/env python3
"""Compatibility entry point for legacy local artifact retention.

Old task prompts can still invoke this command. No mailbox is inspected, no
addresses are recorded and the local copy is never a delivery receipt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

DISABLED = "WORKFLOW_EMAIL_DISABLED"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def deliver_locally(artifact: Path, workspace: Path) -> dict:
    """Copy the artifact without ever silently overwriting earlier evidence."""
    workspace = workspace.expanduser().resolve()
    target_dir = workspace / "delivery"
    target_dir.mkdir(parents=True, exist_ok=True)
    source = artifact.resolve()
    source_hash = sha256(source)
    target = target_dir / artifact.name
    reused = False
    if target.exists():
        if sha256(target) == source_hash:
            reused = True
        else:
            target = target_dir / f"{artifact.stem}-{source_hash[:8]}{artifact.suffix}"
            if target.exists() and sha256(target) != source_hash:
                raise ValueError("delivery name collision; use a distinct run workspace")
            reused = False
    if not target.exists():
        shutil.copy2(source, target)
    return {
        "path": str(target),
        "sha256": sha256(target),
        "bytes": target.stat().st_size,
        "reused": reused,
    }


def build_plan(args: argparse.Namespace) -> dict:
    artifact = Path(args.artifact).expanduser().resolve()
    if not artifact.is_file():
        raise FileNotFoundError(f"artifact not found: {artifact}")
    workspace = Path(args.workspace).expanduser()
    if not workspace.is_absolute():
        raise ValueError("workspace must be an absolute dedicated directory")
    record = {
        "ok": True,
        "stage": "email",
        "status": "not_applicable",
        "reason": DISABLED,
        "workflowType": args.workflow,
        "sent": False,
        "localDelivery": deliver_locally(artifact, workspace),
        "observedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "nextStep": "Retain the verified local artifact. Follow only the configured WeCom policy.",
    }
    return record


def cmd_plan(args: argparse.Namespace) -> int:
    print(json.dumps(build_plan(args), ensure_ascii=False, indent=2))
    return 0


def cmd_note(_: argparse.Namespace) -> int:
    print(json.dumps({
        "policy": DISABLED,
        "reference": "skills/smedc-workflows/references/execution.md",
        "weeklyReport": "local HTML delivery, retain final report",
        "reviewDrafts": "keep frozen nine-column workbook; publication unaffected",
        "forbidden": ["SMTP", "sender override", "second mail server", "fabricated readback"],
    }, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="retain a local artifact for a legacy task")
    p.add_argument("--workflow", required=True)
    p.add_argument("--artifact", required=True)
    p.add_argument("--workspace", required=True)
    for option in ("--allowed-sender", "--host-sender", "--recipients"):
        p.add_argument(option, help=argparse.SUPPRESS)  # Ignore legacy command-line fields.
    p.set_defaults(func=cmd_plan)
    p = sub.add_parser("note", help="print the workflow email policy")
    p.set_defaults(func=cmd_note)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
