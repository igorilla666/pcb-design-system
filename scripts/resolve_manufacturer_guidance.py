#!/usr/bin/env python3
"""Resolve the mandatory human choice when no manufacturer reference design exists."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any


GUIDANCE = Path("docs/manufacturer-guidance.json")
FREEZE = Path("docs/electrical-freeze.json")
BRIEF = Path("docs/design-brief.json")
CHOICES = {
    "provide-reference-design": "provided_reference_design",
    "authorize-custom-llm-design": "authorize_custom_llm_design",
}


def load_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def atomic_write(path: Path, value: dict[str, Any]) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def components_needing_choice(guidance: dict[str, Any]) -> list[dict[str, Any]]:
    pending = []
    for component in guidance.get("components", []):
        if not isinstance(component, dict):
            continue
        search = component.get("search", {})
        reference = search.get("reference_design", {}) if isinstance(search, dict) else {}
        resolution = component.get("user_resolution", {})
        if reference.get("status") == "not_found" and resolution.get("status") != "approved":
            pending.append(component)
    return pending


def freeze_ids(freeze: dict[str, Any], field: str) -> set[str]:
    return {
        str(item["id"])
        for item in freeze.get(field, [])
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
    }


def prompt_choice() -> str:
    print("\nScegli come procedere:")
    print("  1. Inserire un reference design ufficiale già promosso nelle fonti del progetto")
    print("  2. Autorizzare un circuito custom progettato dall'LLM")
    print("  3. Non decidere ora: il progetto resterà bloccato")
    answer = input("Scelta [1-3]: ").strip()
    return {"1": "provide-reference-design", "2": "authorize-custom-llm-design"}.get(answer, "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", default=".")
    parser.add_argument("--ref", help="Component reference to resolve")
    parser.add_argument("--choice", choices=sorted(CHOICES))
    parser.add_argument("--approved-by", help="Human approver identity")
    parser.add_argument("--approval-ref", help="Stable reference to the recorded approval")
    parser.add_argument("--source-ref", help="Controlled freeze source containing the supplied reference design")
    parser.add_argument("--constraints", help="Project-specific limits for custom LLM synthesis")
    parser.add_argument("--requirement-ref", action="append", default=[], help="Approved design-brief requirement ID; repeat as needed")
    args = parser.parse_args()

    root = Path(args.project).expanduser().resolve()
    guidance_path, freeze_path, brief_path = root / GUIDANCE, root / FREEZE, root / BRIEF
    try:
        guidance, brief = load_object(guidance_path), load_object(brief_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"REFERENCE DESIGN RESOLUTION: BLOCKED\n- {exc}")
        return 2

    pending = components_needing_choice(guidance)
    if not pending:
        print("REFERENCE DESIGN RESOLUTION: PASS\nNo unresolved missing reference design.")
        return 0

    print("REFERENCE DESIGN RESOLUTION: USER DECISION REQUIRED")
    for component in pending:
        print(f"- {component.get('ref', '?')}: no manufacturer reference design was found")
    print("Generation remains blocked until the user supplies a reference design or explicitly authorizes a custom LLM design.")

    interactive = args.choice is None and sys.stdin.isatty()
    choice = args.choice
    if choice is None and not interactive:
        print("No authorization recorded; rerun interactively or pass an explicit --choice.")
        return 2
    if interactive:
        choice = prompt_choice()
        if not choice:
            print("No authorization recorded; generation remains blocked.")
            return 2

    target = None
    if args.ref:
        target = next((item for item in pending if item.get("ref") == args.ref), None)
    elif len(pending) == 1:
        target = pending[0]
    elif interactive:
        selected = input("Component reference to resolve: ").strip()
        target = next((item for item in pending if item.get("ref") == selected), None)
    if target is None:
        print("REFERENCE DESIGN RESOLUTION: BLOCKED\n- select one unresolved component with --ref")
        return 2

    approved_by = args.approved_by or (input("Human approver name: ").strip() if interactive else "")
    approval_ref = args.approval_ref or (input("Approval record/reference: ").strip() if interactive else "")
    if not approved_by or not approval_ref:
        print("REFERENCE DESIGN RESOLUTION: BLOCKED\n- --approved-by and --approval-ref are required")
        return 2

    resolution: dict[str, Any] = {
        "status": "approved",
        "choice": CHOICES[choice],
        "approved_by": approved_by,
        "approved_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "approval_kind": "human",
        "approval_ref": approval_ref,
    }
    if choice == "provide-reference-design":
        try:
            freeze = load_object(freeze_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"REFERENCE DESIGN RESOLUTION: BLOCKED\n- {exc}")
            return 2
        source_ref = args.source_ref or (input("Controlled source ID for the reference design: ").strip() if interactive else "")
        if source_ref not in freeze_ids(freeze, "sources"):
            print("REFERENCE DESIGN RESOLUTION: BLOCKED\n- source ID is absent from the controlled electrical-freeze sources")
            return 2
        resolution["provided_source_ref"] = source_ref
        checked = target.setdefault("search", {}).setdefault("official_sources_checked", [])
        if source_ref not in checked:
            checked.append(source_ref)
    else:
        constraints = args.constraints or (input("Constraints for the custom LLM design: ").strip() if interactive else "")
        requirement_refs = list(args.requirement_ref)
        if interactive and not requirement_refs:
            requirement_refs = [item.strip() for item in input("Approved requirement IDs (comma-separated): ").split(",") if item.strip()]
        known_requirements = freeze_ids(brief, "requirements")
        if len(constraints) < 30 or not requirement_refs or not set(requirement_refs) <= known_requirements:
            print("REFERENCE DESIGN RESOLUTION: BLOCKED\n- custom design needs specific constraints and valid approved requirement IDs")
            return 2
        resolution["custom_design_constraints"] = constraints
        resolution["requirement_refs"] = requirement_refs

    target["user_resolution"] = resolution
    guidance["status"] = "draft"
    guidance["reviewed_by"] = None
    guidance["reviewed_at"] = None
    atomic_write(guidance_path, guidance)
    print(f"REFERENCE DESIGN RESOLUTION: RECORDED for {target.get('ref')}")
    if choice == "provide-reference-design":
        print("Review the supplied document and add its applicable recommendation before electrical freeze.")
    print("Manufacturer guidance is now draft: review it, then regenerate/reseal the freeze and independent audit before generation.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
