#!/usr/bin/env python3
"""Compare a generated KiCad electrical manifest with the frozen schematic source."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from check_electrical_freeze import SOURCE_FORMAT
from export_electrical_manifest import export_netlist, manifest_from_netlist


def compare(source: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if source.get("format") != SOURCE_FORMAT or source.get("status") != "frozen":
        errors.append("schematic source must be the live frozen v3 contract")
    if manifest.get("format") != "pcb-design-system/electrical-manifest/v1":
        errors.append("generated manifest must use pcb-design-system/electrical-manifest/v1")
    expected_components = {item.get("ref"): item for item in source.get("components", []) if isinstance(item, dict)}
    actual_components = {item.get("ref"): item for item in manifest.get("components", []) if isinstance(item, dict)}
    if set(expected_components) != set(actual_components):
        errors.append(
            "component inventory differs "
            f"(missing={sorted(set(expected_components) - set(actual_components))}; "
            f"extra={sorted(set(actual_components) - set(expected_components))})"
        )
    for ref in sorted(set(expected_components) & set(actual_components)):
        expected, actual = expected_components[ref], actual_components[ref]
        for source_key, manifest_key in (("value", "value"), ("footprint", "footprint"), ("library_id", "lib_id")):
            if expected.get(source_key) != actual.get(manifest_key):
                errors.append(
                    f"{ref}: {source_key} differs "
                    f"(source={expected.get(source_key)!r}; generated={actual.get(manifest_key)!r})"
                )

    expected_nets = {
        item.get("name"): set(item.get("nodes", []))
        for item in source.get("nets", []) if isinstance(item, dict) and isinstance(item.get("nodes"), list)
    }
    actual_nets = {
        item.get("name"): {f"{node.get('ref')}.{node.get('pin')}" for node in item.get("nodes", []) if isinstance(node, dict)}
        for item in manifest.get("nets", []) if isinstance(item, dict)
    }
    if set(expected_nets) != set(actual_nets):
        errors.append(
            "net inventory differs "
            f"(missing={sorted(set(expected_nets) - set(actual_nets))}; "
            f"extra={sorted(set(actual_nets) - set(expected_nets))})"
        )
    for name in sorted(set(expected_nets) & set(actual_nets)):
        if expected_nets[name] != actual_nets[name]:
            errors.append(
                f"net {name}: nodes differ "
                f"(missing={sorted(expected_nets[name] - actual_nets[name])}; "
                f"extra={sorted(actual_nets[name] - expected_nets[name])})"
            )
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--manifest", type=Path, help="Existing electrical-manifest JSON")
    parser.add_argument("--netlist", type=Path, help="Existing KiCad XML netlist")
    parser.add_argument("--report", type=Path, default=Path("build/pcb-design-check/schematic-source-parity.json"))
    args = parser.parse_args()
    if args.manifest and args.netlist:
        parser.error("pass at most one of --manifest or --netlist")
    root = args.project.expanduser().resolve()
    source_path = root / "docs" / "schematic-source.json"
    report_path = args.report if args.report.is_absolute() else root / args.report
    try:
        source = json.loads(source_path.read_text(encoding="utf-8"))
        if args.manifest:
            manifest_path = args.manifest if args.manifest.is_absolute() else root / args.manifest
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        else:
            if args.netlist:
                netlist = args.netlist if args.netlist.is_absolute() else root / args.netlist
                source_name = netlist.name
            else:
                netlist, source_name = export_netlist(root, report_path)
            manifest = manifest_from_netlist(netlist, source_name)
        errors = compare(source, manifest)
    except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
        errors = [str(exc)]
    report = {
        "format": "pcb-design-system/schematic-source-parity/v1",
        "status": "pass" if not errors else "fail",
        "errors": errors,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if errors:
        print("Schematic source parity: FAIL")
        print("\n".join(f"- {item}" for item in errors))
        return 1
    print("Schematic source parity: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
