#!/usr/bin/env python3
"""Freeze a validated synthesis record into an independent-audit request."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import secrets
import sys
from pathlib import Path

from check_electrical_freeze import (
    AUDIT_REQUEST,
    AUDIT_REQUEST_FORMAT,
    AUDIT_SCOPE,
    BRIEF,
    FREEZE,
    MANUFACTURER_GUIDANCE,
    evaluate_pre_audit,
    sha256,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--request-id", help="Stable audit request identifier; generated when omitted")
    args = parser.parse_args()
    root = args.project.expanduser().resolve()
    report = evaluate_pre_audit(root)
    if not report["pre_audit_valid"]:
        print("Electrical audit request: FAIL — synthesis record is not ready")
        print("\n".join(f"- {item}" for item in report["errors"]))
        return 1

    freeze_path = root / FREEZE
    freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
    source = (root / freeze["schematic_source"]).resolve()
    request = {
        "format": AUDIT_REQUEST_FORMAT,
        "status": "ready",
        "request_id": args.request_id or f"audit-request-{secrets.token_hex(12)}",
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "requested_by": freeze["created_by"],
        "synthesis_run_id": freeze["synthesis_run_id"],
        "design_brief_sha256": sha256(root / BRIEF),
        "schematic_source_sha256": sha256(source),
        "manufacturer_guidance_sha256": sha256(root / MANUFACTURER_GUIDANCE),
        "freeze_sha256": sha256(freeze_path),
        "required_scope": sorted(AUDIT_SCOPE),
        "instructions": (
            "Review in a separate human or agent context. Try to falsify every scope item; "
            "return structured evidence and preserve the complete transcript."
        ),
    }
    destination = root / AUDIT_REQUEST
    destination.write_text(json.dumps(request, indent=2) + "\n", encoding="utf-8")
    print(f"Electrical audit request: READY ({request['request_id']})")
    print(f"Request: {destination}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
