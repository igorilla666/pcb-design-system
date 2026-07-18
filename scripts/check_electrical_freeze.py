#!/usr/bin/env python3
"""Fail-closed authorization gate between electrical synthesis and KiCad generation."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


FREEZE = Path("docs/electrical-freeze.json")
AUDIT = Path("docs/electrical-freeze-audit.json")
SOURCE_FORMAT = "pcb-design-system/schematic-source/v2"
FREEZE_FORMAT = "pcb-design-system/electrical-freeze/v1"
AUDIT_FORMAT = "pcb-design-system/electrical-freeze-audit/v1"
AUDIT_SCOPE = {
    "component_pin_footprint", "net_continuity", "power_network", "stress",
    "operating_states", "safe_states", "source_limits", "generator_completeness",
}
ANALYSIS_KINDS = {
    "power_network", "current_budget", "voltage_threshold", "timing", "energy",
    "thermal", "signal_level", "stability", "stress",
}
PIN_DIRECTIONS = {
    "input", "output", "bidirectional", "passive", "open_collector", "open_drain",
    "power_in", "power_out", "no_connect",
}


class FreezeError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_object(path: Path, errors: list[str], label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f"cannot read {label}: {exc}")
        return {}
    if not isinstance(value, dict):
        errors.append(f"{label} root must be a JSON object")
        return {}
    return value


def text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip()) and value.strip().casefold() not in {"tbd", "todo", "unknown"}


def texts(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(text(item) for item in value)


def objects(value: Any) -> list[dict[str, Any]]:
    return value if isinstance(value, list) and all(isinstance(item, dict) for item in value) else []


def unique_map(items: list[dict[str, Any]], key: str, label: str, errors: list[str]) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(items, start=1):
        identifier = item.get(key)
        if not text(identifier):
            errors.append(f"{label} {index} needs {key}")
        elif identifier in output:
            errors.append(f"duplicate {label} {key}: {identifier}")
        else:
            output[identifier] = item
    return output


def dependency_ids(root: Path) -> set[str]:
    path = root / "docs" / "DEPENDENCIES.md"
    if not path.is_file():
        return set()
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\|\s*([^|]+?)\s*\|", line)
        if match and match.group(1).casefold() not in {"id", "none"} and not set(match.group(1)) <= {"-", ":"}:
            ids.add(match.group(1))
    return ids


def safe_project_path(root: Path, value: Any, label: str, errors: list[str]) -> Path | None:
    if not text(value):
        errors.append(f"{label} must be a non-empty relative path")
        return None
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        errors.append(f"{label} escapes the project: {value}")
        return None
    return candidate


def validate_source(source: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    if source.get("format") != SOURCE_FORMAT:
        errors.append(f"schematic source format must be {SOURCE_FORMAT}")
    if source.get("status") != "frozen":
        errors.append("schematic source status must be frozen")
    if not text(source.get("output")) or not str(source.get("output", "")).endswith(".kicad_sch"):
        errors.append("schematic source output must declare a .kicad_sch path")

    components_raw = objects(source.get("components"))
    if not components_raw:
        errors.append("schematic source needs at least one component")
    components = unique_map(components_raw, "ref", "component", errors)
    observed: dict[str, set[str]] = defaultdict(set)
    node_owner: dict[str, str] = {}
    power_pin_nets: set[str] = set()
    stress_exempt: set[str] = set()
    for ref, component in components.items():
        electrical = component.get("electrical", True)
        for field in ("value", "library_id", "footprint"):
            if not text(component.get(field)):
                errors.append(f"{ref}: missing or unresolved {field}")
        if not texts(component.get("source_refs")):
            errors.append(f"{ref}: source_refs must be a non-empty list")
        pins = objects(component.get("pins"))
        if electrical and not pins:
            errors.append(f"{ref}: electrical component has no complete pin contract")
        if not electrical and pins:
            errors.append(f"{ref}: non-electrical component must not declare electrical pins")
        if text(component.get("stress_exempt_reason")):
            stress_exempt.add(ref)
        pin_numbers: set[str] = set()
        for index, pin in enumerate(pins, start=1):
            number = str(pin.get("number", "")).strip()
            prefix = f"{ref} pin {number or index}"
            if not number or number in pin_numbers:
                errors.append(f"{prefix}: missing or duplicate number")
            pin_numbers.add(number)
            for field in ("name", "function", "source_ref"):
                if not text(pin.get(field)):
                    errors.append(f"{prefix}: missing {field}")
            if str(pin.get("datasheet_pin", "")).strip() != number:
                errors.append(f"{prefix}: datasheet_pin must match the symbol pin number")
            if str(pin.get("footprint_pad", "")).strip() != number:
                errors.append(f"{prefix}: footprint_pad must match the symbol pin number")
            direction = pin.get("direction")
            if direction not in PIN_DIRECTIONS:
                errors.append(f"{prefix}: invalid direction {direction!r}")
            net, no_connect = pin.get("net"), pin.get("no_connect") is True
            if bool(text(net)) == no_connect:
                errors.append(f"{prefix}: declare exactly one of net or no_connect=true")
            if text(net):
                node = f"{ref}.{number}"
                observed[str(net)].add(node)
                if node in node_owner:
                    errors.append(f"pin node appears more than once: {node}")
                node_owner[node] = str(net)
                if direction in {"power_in", "power_out"}:
                    power_pin_nets.add(str(net))

    nets_raw = objects(source.get("nets"))
    if not nets_raw:
        errors.append("schematic source needs a complete net list")
    nets = unique_map(nets_raw, "name", "net", errors)
    declared_nodes: dict[str, set[str]] = {}
    for name, net in nets.items():
        nodes = net.get("nodes")
        if not texts(nodes):
            errors.append(f"net {name}: nodes must be a non-empty list")
            nodes = []
        node_set = set(nodes)
        if len(node_set) != len(nodes):
            errors.append(f"net {name}: duplicate node")
        declared_nodes[name] = node_set
        if len(node_set) == 1 and not text(net.get("allow_single_node_reason")):
            errors.append(f"net {name}: single-node net needs an explicit reason")
        policy = net.get("driver_policy")
        drivers = net.get("driver_nodes")
        if policy not in {"driven", "power", "passive", "external"}:
            errors.append(f"net {name}: invalid driver_policy")
        if not isinstance(drivers, list) or not all(isinstance(item, str) for item in drivers):
            errors.append(f"net {name}: driver_nodes must be a list")
            drivers = []
        if not set(drivers) <= node_set:
            errors.append(f"net {name}: driver_nodes must belong to the net")
        if policy in {"driven", "power"} and not drivers:
            errors.append(f"net {name}: {policy} net has no declared driver")
        if policy in {"passive", "external"} and not text(net.get("driver_rationale")):
            errors.append(f"net {name}: {policy} policy needs driver_rationale")
        if net.get("critical") is True:
            if not texts(net.get("requirement_refs")):
                errors.append(f"net {name}: critical net needs requirement_refs")
            if not text(net.get("safe_state")):
                errors.append(f"net {name}: critical net needs safe_state")
            if not texts(net.get("analysis_refs")):
                errors.append(f"net {name}: critical net needs analysis_refs")
        if not text(net.get("ownership")):
            errors.append(f"net {name}: ownership is required")
    for name in sorted(set(observed) | set(declared_nodes)):
        if observed.get(name, set()) != declared_nodes.get(name, set()):
            missing = sorted(observed.get(name, set()) - declared_nodes.get(name, set()))
            extra = sorted(declared_nodes.get(name, set()) - observed.get(name, set()))
            errors.append(f"net {name}: pin/net bijection differs (missing={missing}; extra={extra})")
    return {
        "components": components, "nets": nets, "power_pin_nets": power_pin_nets,
        "stress_exempt": stress_exempt,
    }


def validate_freeze(root: Path, freeze: dict[str, Any], source: dict[str, Any], context: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    if freeze.get("format") != FREEZE_FORMAT:
        errors.append(f"freeze format must be {FREEZE_FORMAT}")
    if freeze.get("status") != "frozen":
        errors.append("electrical freeze status must be frozen")
    for field in ("created_by", "synthesis_run_id"):
        if not text(freeze.get(field)):
            errors.append(f"electrical freeze needs {field}")
    summary = freeze.get("human_summary")
    if not text(summary) or not 40 <= len(summary.strip()) <= 5000:
        errors.append("human_summary must contain 40 to 5000 characters")

    source_path = safe_project_path(root, freeze.get("schematic_source"), "schematic_source", errors)
    if source_path and source_path.is_file() and freeze.get("schematic_source_sha256") != sha256(source_path):
        errors.append("schematic_source_sha256 is stale or incorrect")

    ledger = dependency_ids(root)
    sources = unique_map(objects(freeze.get("sources")), "id", "source", errors)
    if not sources:
        errors.append("freeze needs controlled sources")
    for source_id, item in sources.items():
        if item.get("dependency_id") not in ledger:
            errors.append(f"source {source_id}: dependency_id is absent from docs/DEPENDENCIES.md")
        if not text(item.get("locator")) or not text(item.get("conditions")):
            errors.append(f"source {source_id}: locator and conditions are required")
    source_ids = set(sources)
    for ref, component in context["components"].items():
        if not set(component.get("source_refs", [])) <= source_ids:
            errors.append(f"{ref}: component source_refs contain unknown ids")
        for pin in objects(component.get("pins")):
            if pin.get("source_ref") not in source_ids:
                errors.append(f"{ref}.{pin.get('number')}: pin source_ref is unknown")

    requirements = unique_map(objects(freeze.get("requirements")), "id", "requirement", errors)
    decisions = unique_map(objects(freeze.get("decisions")), "id", "decision", errors)
    if not requirements or not decisions:
        errors.append("freeze needs requirements and decisions")
    for req_id, requirement in requirements.items():
        if requirement.get("status") != "satisfied" or not text(requirement.get("statement")):
            errors.append(f"requirement {req_id}: must be satisfied and have a statement")
        if not texts(requirement.get("decision_refs")):
            errors.append(f"requirement {req_id}: decision_refs are required")
        if not isinstance(requirement.get("net_refs"), list):
            errors.append(f"requirement {req_id}: net_refs must be a list")
        if not set(requirement.get("decision_refs", [])) <= set(decisions):
            errors.append(f"requirement {req_id}: references unknown decisions")
        if not set(requirement.get("net_refs", [])) <= set(context["nets"]):
            errors.append(f"requirement {req_id}: references unknown nets")
    for decision_id, decision in decisions.items():
        if not text(decision.get("rationale")) or not texts(decision.get("source_refs")):
            errors.append(f"decision {decision_id}: rationale and source_refs are required")
        if not texts(decision.get("requirement_refs")) or not set(decision.get("requirement_refs", [])) <= set(requirements):
            errors.append(f"decision {decision_id}: requirement_refs are missing or unknown")
        if not set(decision.get("source_refs", [])) <= source_ids:
            errors.append(f"decision {decision_id}: source_refs contain unknown ids")
    for name, net in context["nets"].items():
        if net.get("critical") is True and not set(net.get("requirement_refs", [])) <= set(requirements):
            errors.append(f"net {name}: requirement_refs contain unknown ids")

    analyses = unique_map(objects(freeze.get("analyses")), "id", "analysis", errors)
    if not analyses:
        errors.append("freeze needs structured worst-case analyses")
    for analysis_id, analysis in analyses.items():
        if analysis.get("kind") not in ANALYSIS_KINDS or analysis.get("status") != "pass":
            errors.append(f"analysis {analysis_id}: kind must be supported and status must be pass")
        if not text(analysis.get("expression")) or not objects(analysis.get("inputs")):
            errors.append(f"analysis {analysis_id}: expression and inputs are required")
        for item in objects(analysis.get("inputs")):
            if not text(item.get("name")) or not isinstance(item.get("value"), (int, float)):
                errors.append(f"analysis {analysis_id}: every input needs name and numeric value")
            if not isinstance(item.get("tolerance"), (int, float)) or not text(item.get("unit")):
                errors.append(f"analysis {analysis_id}: every input needs tolerance and unit")
            if item.get("basis") != "guaranteed":
                errors.append(f"analysis {analysis_id}: pass cannot rely on typical or measured-only input")
            if item.get("source_ref") not in source_ids or not text(item.get("conditions")):
                errors.append(f"analysis {analysis_id}: input source and operating conditions are required")
        result = analysis.get("result")
        if not isinstance(result, dict) or not all(isinstance(result.get(key), (int, float)) for key in ("min", "max")) or not text(result.get("unit")):
            errors.append(f"analysis {analysis_id}: result needs numeric min/max and unit")
        if not objects(analysis.get("limits")):
            errors.append(f"analysis {analysis_id}: at least one checked limit is required")
        for limit in objects(analysis.get("limits")):
            if limit.get("status") != "pass" or not text(limit.get("name")):
                errors.append(f"analysis {analysis_id}: every limit needs a name and pass status")

    for name, net in context["nets"].items():
        refs = net.get("analysis_refs", [])
        if net.get("critical") is True and not set(refs) <= set(analyses):
            errors.append(f"net {name}: analysis_refs contain unknown ids")

    domains = unique_map(objects(freeze.get("power_domains")), "id", "power domain", errors)
    if not domains:
        errors.append("freeze needs at least one complete power domain")
    covered_power_nets: set[str] = set()
    for domain_id, domain in domains.items():
        rail, ground = domain.get("rail_net"), domain.get("ground_net")
        if rail not in context["nets"] or ground not in context["nets"]:
            errors.append(f"power domain {domain_id}: rail_net and ground_net must exist")
        else:
            covered_power_nets.update({rail, ground})
        if not texts(domain.get("source_nodes")) or not texts(domain.get("consumers")):
            errors.append(f"power domain {domain_id}: source_nodes and consumers are required")
        elif rail in context["nets"] and not set(domain.get("source_nodes", [])) <= set(context["nets"][rail].get("nodes", [])):
            errors.append(f"power domain {domain_id}: source_nodes must belong to rail_net")
        if not set(domain.get("consumers", [])) <= set(context["components"]):
            errors.append(f"power domain {domain_id}: unknown consumers")
        if not text(domain.get("safe_state")):
            errors.append(f"power domain {domain_id}: safe_state is required")
        refs = domain.get("analysis_refs")
        if not texts(refs) or not set(refs) <= set(analyses):
            errors.append(f"power domain {domain_id}: analysis_refs are missing or unknown")
        kinds = {analyses[ref].get("kind") for ref in refs or [] if ref in analyses}
        if not {"power_network", "current_budget"} <= kinds:
            errors.append(f"power domain {domain_id}: needs whole-network and current-budget analyses")
    missing_power = context["power_pin_nets"] - covered_power_nets
    if missing_power:
        errors.append("power pins use rails absent from power_domains: " + ", ".join(sorted(missing_power)))

    stress = unique_map(objects(freeze.get("component_stress")), "ref", "stress record", errors)
    expected_stress = {ref for ref, item in context["components"].items() if item.get("electrical", True)} - context["stress_exempt"]
    if set(stress) != expected_stress:
        errors.append(
            "component/stress inventory is not bijective "
            f"(missing={sorted(expected_stress - set(stress))}; extra={sorted(set(stress) - expected_stress)})"
        )
    for ref, item in stress.items():
        if item.get("status") != "pass" or not texts(item.get("analysis_refs")) or not set(item.get("analysis_refs", [])) <= set(analyses):
            errors.append(f"stress record {ref}: pass and valid analysis_refs are required")
        if not texts(item.get("source_refs")) or not set(item.get("source_refs", [])) <= source_ids:
            errors.append(f"stress record {ref}: valid source_refs are required")

    controls = unique_map(objects(freeze.get("control_signals")), "name", "control signal", errors)
    for name, control in controls.items():
        if not text(control.get("owner")) or not text(control.get("role")) or not text(control.get("safe_state")):
            errors.append(f"control signal {name}: owner, one role and safe_state are required")
        if not texts(control.get("requirement_refs")) or not set(control.get("requirement_refs", [])) <= set(requirements):
            errors.append(f"control signal {name}: requirement_refs are missing or unknown")
    states = unique_map(objects(freeze.get("operating_states")), "id", "operating state", errors)
    if not states:
        errors.append("freeze needs operating_states, including safe power-up and power-down")
    for state_id, state in states.items():
        state_controls = state.get("controls")
        rails = state.get("rails")
        if not isinstance(state_controls, dict) or set(state_controls) != set(controls):
            errors.append(f"state {state_id}: controls must cover every control signal exactly once")
        if not isinstance(rails, dict) or set(rails) != set(domains):
            errors.append(f"state {state_id}: rails must cover every power domain exactly once")
        if not text(state.get("safe_state")) or not isinstance(state.get("max_duration_s"), (int, float)) or state.get("max_duration_s", 0) <= 0:
            errors.append(f"state {state_id}: safe_state and positive max_duration_s are required")
        if not isinstance(state.get("active_sources"), list) or not isinstance(state.get("switches"), list) or not isinstance(state.get("loads"), list):
            errors.append(f"state {state_id}: active_sources, switches and loads must be lists")
        if not texts(state.get("analysis_refs")) or not set(state.get("analysis_refs", [])) <= set(analyses):
            errors.append(f"state {state_id}: valid analysis_refs are required")

    assumptions = objects(freeze.get("assumptions"))
    if not isinstance(freeze.get("assumptions"), list):
        errors.append("assumptions must be a list")
    for index, assumption in enumerate(assumptions, start=1):
        if assumption.get("status") != "accepted" or not text(assumption.get("approval_ref")):
            errors.append(f"assumption {index}: unresolved/blocking assumption prevents freeze")
    if freeze.get("open_questions") != []:
        errors.append("open_questions must be an explicit empty list")
    return {"sources": sources, "requirements": requirements, "decisions": decisions, "analyses": analyses, "domains": domains, "states": states}


def validate_audit(root: Path, audit: dict[str, Any], freeze: dict[str, Any], source_path: Path | None, errors: list[str]) -> None:
    if audit.get("format") != AUDIT_FORMAT or audit.get("status") != "passed" or audit.get("verdict") != "pass":
        errors.append("independent audit must use the v1 format with status/verdict passed/pass")
    if audit.get("freeze_sha256") != sha256(root / FREEZE):
        errors.append("independent audit freeze_sha256 is stale or incorrect")
    if source_path and source_path.is_file() and audit.get("schematic_source_sha256") != sha256(source_path):
        errors.append("independent audit schematic_source_sha256 is stale or incorrect")
    auditor = audit.get("auditor")
    if (
        not isinstance(auditor, dict) or not text(auditor.get("id"))
        or not text(auditor.get("audit_run_id")) or auditor.get("kind") not in {"human", "agent"}
    ):
        errors.append("independent audit needs auditor.id, audit_run_id and kind human/agent")
        auditor = {}
    if not text(audit.get("audited_at")):
        errors.append("independent audit needs audited_at")
    if auditor.get("id") == freeze.get("created_by") or auditor.get("audit_run_id") == freeze.get("synthesis_run_id"):
        errors.append("audit is not independent from the synthesis author/run")
    independence = audit.get("independence")
    if not isinstance(independence, dict) or independence.get("declared") is not True or independence.get("separate_context") is not True:
        errors.append("audit must declare independent authorship and a separate context")
    checks = objects(audit.get("scope_checks"))
    checked = {item.get("id") for item in checks if item.get("status") == "pass" and text(item.get("evidence"))}
    if checked != AUDIT_SCOPE:
        errors.append("audit scope must PASS every required check with evidence")
    if audit.get("blocking_findings") != []:
        errors.append("audit blocking_findings must be an explicit empty list")
    reviewed = set(audit.get("reviewed_files", [])) if texts(audit.get("reviewed_files")) else set()
    required_reviewed = {FREEZE.as_posix(), str(freeze.get("schematic_source", "")).replace("\\", "/")}
    if not required_reviewed <= reviewed:
        errors.append("audit reviewed_files must include the freeze and schematic source")


def evaluate(project: Path, *, write_report: bool = True, report_dir: Path | None = None) -> dict[str, Any]:
    root = project.expanduser().resolve()
    errors: list[str] = []
    freeze_path, audit_path = root / FREEZE, root / AUDIT
    freeze = load_object(freeze_path, errors, str(FREEZE))
    source_path = safe_project_path(root, freeze.get("schematic_source"), "schematic_source", errors) if freeze else None
    source = load_object(source_path, errors, "schematic source") if source_path else {}
    context = validate_source(source, errors)
    counts = validate_freeze(root, freeze, source, context, errors)
    audit = load_object(audit_path, errors, str(AUDIT))
    if freeze_path.is_file():
        validate_audit(root, audit, freeze, source_path, errors)
    report = {
        "format": "pcb-design-system/electrical-freeze-check/v1",
        "status": "pass" if not errors else "fail",
        "generation_authorized": not errors,
        "freeze_sha256": sha256(freeze_path) if freeze_path.is_file() else None,
        "schematic_source_sha256": sha256(source_path) if source_path and source_path.is_file() else None,
        "counts": {
            "components": len(context.get("components", {})), "nets": len(context.get("nets", {})),
            "requirements": len(counts.get("requirements", {})), "analyses": len(counts.get("analyses", {})),
            "power_domains": len(counts.get("domains", {})), "operating_states": len(counts.get("states", {})),
        },
        "errors": errors,
    }
    if write_report:
        destination = (report_dir or root / "build" / "pcb-design-check").resolve()
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "electrical-freeze.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def require_generation_authorized(project: Path) -> dict[str, Any]:
    """Project generators must call this before creating or changing KiCad files."""
    report = evaluate(project)
    if not report["generation_authorized"]:
        raise FreezeError("KiCad generation blocked by electrical freeze: " + "; ".join(report["errors"]))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--no-write-report", action="store_true")
    args = parser.parse_args()
    report = evaluate(args.project, write_report=not args.no_write_report, report_dir=args.report_dir)
    if report["generation_authorized"]:
        counts = report["counts"]
        print(
            "Electrical freeze: PASS — GENERATION AUTHORIZED "
            f"({counts['components']} components; {counts['nets']} nets; "
            f"{counts['analyses']} analyses; independent audit PASS)"
        )
        return 0
    print("Electrical freeze: FAIL — GENERATION BLOCKED")
    print("\n".join(f"- {item}" for item in report["errors"]))
    return 1


if __name__ == "__main__":
    sys.exit(main())
