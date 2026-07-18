#!/usr/bin/env python3
"""Run an electrical audit command in an isolated process and seal its evidence."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from check_electrical_freeze import AUDIT_REQUEST, BRIEF, FREEZE, MANUFACTURER_GUIDANCE


SCRIPT_DIR = Path(__file__).resolve().parent


def safe_id(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", value).strip("-.")
    if not cleaned:
        raise ValueError("audit run id must contain a portable character")
    return cleaned


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--auditor-id", required=True)
    parser.add_argument("--audit-run-id", required=True)
    parser.add_argument("--context-id", required=True)
    parser.add_argument("--kind", choices=("human", "agent"), default="agent")
    parser.add_argument(
        "--execution-mode", choices=("separate-agent-task", "separate-process", "human-review", "external-review"),
        default="separate-process",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Use -- before the independent auditor command")
    args = parser.parse_args()
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("an independent auditor command is required after --")
    root = args.project.expanduser().resolve()
    try:
        run_id = safe_id(args.audit_run_id)
        freeze = json.loads((root / FREEZE).read_text(encoding="utf-8"))
        if args.auditor_id == freeze.get("created_by") or args.audit_run_id == freeze.get("synthesis_run_id"):
            raise ValueError("auditor identity/run must differ from the synthesis identity/run")
        if args.context_id in {freeze.get("synthesis_run_id"), args.audit_run_id}:
            raise ValueError("context id must identify a distinct audit context")
        prepared = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "prepare_electrical_audit.py"), str(root)],
            cwd=root, check=False, capture_output=True, text=True,
        )
        if prepared.returncode != 0:
            print("Independent audit: BLOCKED\n" + (prepared.stdout + prepared.stderr).strip())
            return 1
        request = json.loads((root / AUDIT_REQUEST).read_text(encoding="utf-8"))
        source_path = (root / freeze["schematic_source"]).resolve()
        packet = {
            "format": "pcb-design-system/electrical-audit-packet/v1",
            "instructions": (
                "Attempt to falsify every required scope. Write JSON to PCB_AUDIT_OUTPUT with status, verdict, "
                "evidence, scope_checks and blocking_findings. Evidence must be specific and traceable."
            ),
            "request": request,
            "design_brief": json.loads((root / BRIEF).read_text(encoding="utf-8")),
            "schematic_source": json.loads(source_path.read_text(encoding="utf-8")),
            "manufacturer_guidance": json.loads((root / MANUFACTURER_GUIDANCE).read_text(encoding="utf-8")),
            "electrical_freeze": freeze,
        }
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Independent audit: FAIL\n- {exc}")
        return 1

    with tempfile.TemporaryDirectory(prefix="pcb-independent-audit-") as temporary:
        isolated = Path(temporary)
        packet_path = isolated / "audit-packet.json"
        output_path = isolated / "audit-result.json"
        packet_path.write_text(json.dumps(packet, indent=2) + "\n", encoding="utf-8")
        environment = os.environ.copy()
        environment["PCB_AUDIT_PACKET"] = str(packet_path)
        environment["PCB_AUDIT_OUTPUT"] = str(output_path)
        result = subprocess.run(command, cwd=isolated, env=environment, check=False, capture_output=True, text=True)
        transcript_text = (
            f"Audit run: {args.audit_run_id}\nContext: {args.context_id}\n"
            f"Timestamp: {dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}\n"
            f"Exit code: {result.returncode}\n\nSTDOUT\n{result.stdout}\n\nSTDERR\n{result.stderr}\n"
        )
        if result.returncode != 0 or not output_path.is_file():
            print("Independent audit: FAIL — auditor command did not produce a result")
            print(transcript_text)
            return 1
        try:
            draft = json.loads(output_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"Independent audit: FAIL\n- invalid audit result: {exc}")
            return 1

    draft["auditor"] = {
        "id": args.auditor_id, "audit_run_id": args.audit_run_id,
        "context_id": args.context_id, "kind": args.kind,
    }
    draft["independence"] = {
        "declared": True, "separate_context": True, "execution_mode": args.execution_mode,
    }
    audit_dir = root / "docs" / "audits"
    audit_dir.mkdir(parents=True, exist_ok=True)
    draft_path = audit_dir / f"{run_id}-draft.json"
    transcript_path = audit_dir / f"{run_id}-transcript.txt"
    draft_path.write_text(json.dumps(draft, indent=2) + "\n", encoding="utf-8")
    transcript_path.write_text(transcript_text, encoding="utf-8")
    sealed = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "seal_electrical_audit.py"), str(root), str(draft_path), str(transcript_path)],
        cwd=root, check=False, capture_output=True, text=True,
    )
    print((sealed.stdout + sealed.stderr).strip())
    return sealed.returncode


if __name__ == "__main__":
    sys.exit(main())
