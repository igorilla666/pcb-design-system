#!/usr/bin/env python3
"""Bind a separate-context audit draft and transcript to the live synthesis hashes."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from check_electrical_freeze import (
    AUDIT, AUDIT_FORMAT, AUDIT_REQUEST, BRIEF, FREEZE, MANUFACTURER_GUIDANCE,
    evaluate, sha256,
)


def project_file(root: Path, path: Path, label: str) -> Path:
    candidate = path.resolve() if path.is_absolute() else (root / path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{label} must remain inside the project") from exc
    if not candidate.is_file():
        raise ValueError(f"{label} is missing: {candidate}")
    return candidate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("draft", type=Path, help="Audit JSON produced by the separate context")
    parser.add_argument("transcript", type=Path, help="Complete audit transcript stored inside the project")
    args = parser.parse_args()
    root = args.project.expanduser().resolve()
    try:
        draft_path = project_file(root, args.draft, "audit draft")
        transcript = project_file(root, args.transcript, "audit transcript")
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        request_path = project_file(root, AUDIT_REQUEST, "audit request")
        request = json.loads(request_path.read_text(encoding="utf-8"))
        freeze_path = project_file(root, FREEZE, "electrical freeze")
        freeze = json.loads(freeze_path.read_text(encoding="utf-8"))
        source = project_file(root, Path(freeze["schematic_source"]), "schematic source")
    except (OSError, ValueError, json.JSONDecodeError, KeyError) as exc:
        print(f"Electrical audit seal: FAIL\n- {exc}")
        return 1

    audit = dict(draft)
    audit.update({
        "format": AUDIT_FORMAT,
        "request_id": request.get("request_id"),
        "audit_request_sha256": sha256(request_path),
        "design_brief_sha256": sha256(root / BRIEF),
        "schematic_source_sha256": sha256(source),
        "manufacturer_guidance_sha256": sha256(root / MANUFACTURER_GUIDANCE),
        "freeze_sha256": sha256(freeze_path),
        "audited_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "transcript_path": transcript.relative_to(root).as_posix(),
        "transcript_sha256": sha256(transcript),
        "reviewed_files": [
            BRIEF.as_posix(), AUDIT_REQUEST.as_posix(), FREEZE.as_posix(),
            Path(freeze["schematic_source"]).as_posix(), MANUFACTURER_GUIDANCE.as_posix(),
        ],
    })
    destination = root / AUDIT
    destination.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    report = evaluate(root)
    if not report["generation_authorized"]:
        print("Electrical audit seal: RECORDED — GENERATION BLOCKED")
        print("\n".join(f"- {item}" for item in report["errors"]))
        return 1
    print("Electrical audit seal: PASS — live hashes and independent evidence verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
