#!/usr/bin/env python3
"""Fail-closed authorization gate between electrical synthesis and KiCad generation."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any


BRIEF = Path("docs/design-brief.json")
FREEZE = Path("docs/electrical-freeze.json")
MANUFACTURER_GUIDANCE = Path("docs/manufacturer-guidance.json")
AUDIT = Path("docs/electrical-freeze-audit.json")
AUDIT_REQUEST = Path("docs/electrical-freeze-audit-request.json")
BRIEF_FORMAT = "pcb-design-system/design-brief/v1"
SOURCE_FORMAT = "pcb-design-system/schematic-source/v3"
FREEZE_FORMAT = "pcb-design-system/electrical-freeze/v3"
GUIDANCE_FORMAT = "pcb-design-system/manufacturer-guidance/v2"
AUDIT_REQUEST_FORMAT = "pcb-design-system/electrical-freeze-audit-request/v2"
AUDIT_FORMAT = "pcb-design-system/electrical-freeze-audit/v3"
AUDIT_SCOPE = {
    "component_pin_footprint", "net_continuity", "power_network", "stress",
    "operating_states", "safe_states", "source_limits", "manufacturer_guidance",
    "generator_completeness",
}
GUIDANCE_SEARCH_SCOPE = {"datasheet", "reference_designs", "application_notes", "layout_guidance"}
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


def number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def timestamp(value: Any) -> bool:
    if not text(value):
        return False
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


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


def dependency_records(root: Path) -> dict[str, list[str]]:
    path = root / "docs" / "DEPENDENCIES.md"
    if not path.is_file():
        return {}
    records: dict[str, list[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not re.match(r"^\|.*\|\s*$", line):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if not cells or cells[0].casefold() in {"id", "none"} or set(cells[0]) <= {"-", ":"}:
            continue
        records[cells[0]] = cells
    return records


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


def validate_brief(brief: dict[str, Any], errors: list[str]) -> dict[str, Any]:
    if brief.get("format") != BRIEF_FORMAT:
        errors.append(f"design brief format must be {BRIEF_FORMAT}")
    if brief.get("status") != "approved":
        errors.append("design brief status must be approved")
    for field in ("original_request", "approved_by", "approved_at", "approval_ref"):
        if not text(brief.get(field)):
            errors.append(f"design brief needs {field}")
    if text(brief.get("approved_at")) and not timestamp(brief.get("approved_at")):
        errors.append("design brief approved_at must be an ISO-8601 timestamp with timezone")
    if brief.get("approval_kind") != "human":
        errors.append("design brief must record approval_kind human")
    if brief.get("open_questions") != []:
        errors.append("design brief open_questions must be an explicit empty list")

    clarifications = unique_map(objects(brief.get("clarifications")), "id", "clarification", errors)
    for item_id, item in clarifications.items():
        if not text(item.get("question")) or not text(item.get("answer")):
            errors.append(f"clarification {item_id}: question and answer are required")

    requirements = unique_map(objects(brief.get("requirements")), "id", "brief requirement", errors)
    if not requirements:
        errors.append("design brief needs at least one approved requirement")
    allowed_categories = {"functional", "electrical", "safety", "environmental", "mechanical", "manufacturing", "test"}
    for requirement_id, requirement in requirements.items():
        if requirement.get("category") not in allowed_categories or not text(requirement.get("statement")):
            errors.append(f"brief requirement {requirement_id}: category and statement are required")
        origin = requirement.get("origin")
        if origin != "original_request" and origin not in clarifications:
            errors.append(f"brief requirement {requirement_id}: origin must identify the request or a clarification")
        acceptance = requirement.get("acceptance")
        if not isinstance(acceptance, dict) or not text(acceptance.get("criterion")):
            errors.append(f"brief requirement {requirement_id}: a human-readable acceptance criterion is required")

    scenarios = unique_map(objects(brief.get("scenarios")), "id", "brief scenario", errors)
    if not scenarios:
        errors.append("design brief needs at least one operating or safety scenario")
    for scenario_id, scenario in scenarios.items():
        if not text(scenario.get("name")) or not text(scenario.get("trigger")) or not text(scenario.get("expected_safe_state")):
            errors.append(f"brief scenario {scenario_id}: name, trigger and expected_safe_state are required")
        refs = scenario.get("requirement_refs")
        if not texts(refs) or not set(refs) <= set(requirements):
            errors.append(f"brief scenario {scenario_id}: requirement_refs are missing or unknown")
    return {"requirements": requirements, "scenarios": scenarios, "clarifications": clarifications}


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
    node_directions: dict[str, str] = {}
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
                node_directions[node] = str(direction)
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
        expected_driver_directions = {"output", "open_collector", "open_drain", "bidirectional"}
        if policy == "power":
            expected_driver_directions = {"power_out"}
        if policy in {"driven", "power"}:
            wrong = sorted(node for node in drivers if node_directions.get(node) not in expected_driver_directions)
            if wrong:
                errors.append(f"net {name}: driver direction is incompatible for {wrong}")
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
        "stress_exempt": stress_exempt, "node_directions": node_directions,
    }


def validate_manufacturer_guidance(
    guidance: dict[str, Any],
    context: dict[str, Any],
    source_ids: set[str],
    analysis_ids: set[str],
    requirement_ids: set[str],
    errors: list[str],
) -> dict[str, dict[str, Any]]:
    """Require an explicit manufacturer-implementation review for every component."""
    if guidance.get("format") != GUIDANCE_FORMAT:
        errors.append(f"manufacturer guidance format must be {GUIDANCE_FORMAT}")
    if guidance.get("status") != "reviewed":
        errors.append("manufacturer guidance status must be reviewed")
    if not text(guidance.get("reviewed_by")) or not timestamp(guidance.get("reviewed_at")):
        errors.append("manufacturer guidance needs reviewed_by and a timezone-aware reviewed_at")
    records = unique_map(objects(guidance.get("components")), "ref", "manufacturer guidance component", errors)
    expected = set(context.get("components", {}))
    if set(records) != expected:
        errors.append(
            "manufacturer guidance/component inventory is not bijective "
            f"(missing={sorted(expected - set(records))}; extra={sorted(set(records) - expected)})"
        )
    for ref, item in records.items():
        provided_reference_source: str | None = None
        component = context.get("components", {}).get(ref, {})
        if item.get("component_value") != component.get("value"):
            errors.append(f"manufacturer guidance {ref}: component_value must match the schematic")
        if not text(item.get("manufacturer")) or not text(item.get("mpn")):
            errors.append(f"manufacturer guidance {ref}: exact manufacturer and mpn are required")
        search = item.get("search")
        if not isinstance(search, dict):
            errors.append(f"manufacturer guidance {ref}: search record is required")
            search = {}
        checked = search.get("official_sources_checked")
        if not texts(checked) or not set(checked) <= source_ids:
            errors.append(f"manufacturer guidance {ref}: official_sources_checked are missing or unknown")
        scope = search.get("scope")
        if not texts(scope) or set(scope) != GUIDANCE_SEARCH_SCOPE or len(scope) != len(GUIDANCE_SEARCH_SCOPE):
            errors.append(f"manufacturer guidance {ref}: search must cover every required official-source scope")
        outcome = search.get("outcome")
        if outcome not in {"guidance_found", "no_applicable_guidance"}:
            errors.append(f"manufacturer guidance {ref}: search outcome is invalid")

        reference_design = search.get("reference_design")
        if not isinstance(reference_design, dict):
            errors.append(f"manufacturer guidance {ref}: reference_design search result is required")
            reference_design = {}
        reference_status = reference_design.get("status")
        checked_locations = reference_design.get("checked_locations")
        if not texts(checked_locations):
            errors.append(f"manufacturer guidance {ref}: reference_design checked_locations are required")
        if reference_status == "found":
            reference_sources = reference_design.get("source_refs")
            if not texts(reference_sources) or not set(reference_sources) <= source_ids:
                errors.append(f"manufacturer guidance {ref}: found reference design needs valid source_refs")
            if item.get("user_resolution") not in (None, {}):
                errors.append(f"manufacturer guidance {ref}: user_resolution is only allowed when no reference design was found")
        elif reference_status == "not_found":
            resolution = item.get("user_resolution")
            if not isinstance(resolution, dict):
                errors.append(
                    f"manufacturer guidance {ref}: no reference design found; explicit human choice is required"
                )
                resolution = {}
            if resolution.get("status") != "approved" or resolution.get("approval_kind") != "human":
                errors.append(f"manufacturer guidance {ref}: reference-design choice needs explicit human approval")
            if not text(resolution.get("approved_by")) or not timestamp(resolution.get("approved_at")):
                errors.append(f"manufacturer guidance {ref}: reference-design choice needs approver and timestamp")
            if not text(resolution.get("approval_ref")):
                errors.append(f"manufacturer guidance {ref}: reference-design choice needs approval_ref")
            choice = resolution.get("choice")
            if choice == "provided_reference_design":
                provided = resolution.get("provided_source_ref")
                if provided not in source_ids:
                    errors.append(f"manufacturer guidance {ref}: provided reference design is not a controlled freeze source")
                elif provided not in set(checked or []):
                    errors.append(f"manufacturer guidance {ref}: provided reference design must be included in official_sources_checked")
                else:
                    provided_reference_source = str(provided)
            elif choice == "authorize_custom_llm_design":
                constraints = resolution.get("custom_design_constraints")
                requirement_refs = resolution.get("requirement_refs")
                if not text(constraints) or len(str(constraints).strip()) < 30:
                    errors.append(f"manufacturer guidance {ref}: custom LLM design needs specific constraints")
                if not texts(requirement_refs) or not set(requirement_refs) <= requirement_ids:
                    errors.append(f"manufacturer guidance {ref}: custom LLM design needs valid approved requirement_refs")
                if "decision_refs" in resolution:
                    errors.append(
                        f"manufacturer guidance {ref}: pre-synthesis authorization must not depend on decision_refs"
                    )
            else:
                errors.append(
                    f"manufacturer guidance {ref}: choose provided_reference_design or authorize_custom_llm_design"
                )
        else:
            errors.append(f"manufacturer guidance {ref}: reference_design status must be found or not_found")

        recommendations = unique_map(objects(item.get("recommendations")), "id", f"manufacturer guidance {ref} recommendation", errors)
        if provided_reference_source and not any(
            recommendation.get("source_ref") == provided_reference_source
            for recommendation in recommendations.values()
        ):
            errors.append(
                f"manufacturer guidance {ref}: supplied reference design must be reviewed into a recommendation"
            )
        if outcome == "guidance_found" and not recommendations:
            errors.append(f"manufacturer guidance {ref}: guidance_found needs recommendations")
        if outcome == "no_applicable_guidance":
            reason = item.get("no_guidance_reason")
            if recommendations or not text(reason) or len(str(reason).strip()) < 30:
                errors.append(
                    f"manufacturer guidance {ref}: no_applicable_guidance needs no recommendations and a specific reason"
                )

        deviations = unique_map(objects(item.get("deviations")), "id", f"manufacturer guidance {ref} deviation", errors)
        deviation_by_recommendation: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for deviation in deviations.values():
            recommendation_ref = deviation.get("recommendation_ref")
            deviation_by_recommendation[str(recommendation_ref)].append(deviation)
            if recommendation_ref not in recommendations:
                errors.append(f"manufacturer guidance {ref}: deviation references an unknown recommendation")
            if not text(deviation.get("change")) or not text(deviation.get("reason")):
                errors.append(f"manufacturer guidance {ref}: deviation needs change and reason")
            analysis_refs = deviation.get("analysis_refs")
            if not texts(analysis_refs) or not set(analysis_refs) <= analysis_ids:
                errors.append(f"manufacturer guidance {ref}: deviation needs valid worst-case analysis_refs")
            if deviation.get("status") != "verified" or not text(deviation.get("validation_evidence")):
                errors.append(f"manufacturer guidance {ref}: deviation must be verified with validation evidence")

        for recommendation_id, recommendation in recommendations.items():
            if recommendation.get("category") not in {
                "topology", "external_components", "protection", "startup_shutdown",
                "stability", "thermal", "layout", "test",
            }:
                errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: invalid category")
            if not text(recommendation.get("statement")) or not text(recommendation.get("conditions")):
                errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: statement and conditions are required")
            if recommendation.get("source_ref") not in source_ids or not text(recommendation.get("locator")):
                errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: source and locator are required")
            decision = recommendation.get("decision")
            if decision == "adopted":
                if not text(recommendation.get("implementation_note")):
                    errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: adopted guidance needs implementation_note")
                if deviation_by_recommendation.get(recommendation_id):
                    errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: adopted guidance cannot have a deviation")
            elif decision == "deviated":
                if len(deviation_by_recommendation.get(recommendation_id, [])) != 1:
                    errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: deviated guidance needs exactly one verified deviation")
            elif decision == "not_applicable":
                reason = recommendation.get("not_applicable_reason")
                if not text(reason) or len(str(reason).strip()) < 20:
                    errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: not_applicable needs a reason")
                if deviation_by_recommendation.get(recommendation_id):
                    errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: not_applicable cannot have a deviation")
            else:
                errors.append(f"manufacturer guidance {ref} recommendation {recommendation_id}: decision must be adopted, deviated or not_applicable")
    return records


def validate_freeze(
    root: Path,
    freeze: dict[str, Any],
    source: dict[str, Any],
    guidance: dict[str, Any],
    context: dict[str, Any],
    brief_context: dict[str, Any],
    errors: list[str],
) -> dict[str, Any]:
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

    brief_path = safe_project_path(root, freeze.get("design_brief"), "design_brief", errors)
    if brief_path and brief_path != (root / BRIEF).resolve():
        errors.append(f"design_brief must be {BRIEF.as_posix()}")
    if brief_path and brief_path.is_file() and freeze.get("design_brief_sha256") != sha256(brief_path):
        errors.append("design_brief_sha256 is stale or incorrect")

    source_path = safe_project_path(root, freeze.get("schematic_source"), "schematic_source", errors)
    if source_path and source_path.is_file() and freeze.get("schematic_source_sha256") != sha256(source_path):
        errors.append("schematic_source_sha256 is stale or incorrect")
    guidance_path = safe_project_path(
        root, freeze.get("manufacturer_guidance"), "manufacturer_guidance", errors
    )
    if guidance_path and guidance_path != (root / MANUFACTURER_GUIDANCE).resolve():
        errors.append(f"manufacturer_guidance must be {MANUFACTURER_GUIDANCE.as_posix()}")
    if (
        guidance_path and guidance_path.is_file()
        and freeze.get("manufacturer_guidance_sha256") != sha256(guidance_path)
    ):
        errors.append("manufacturer_guidance_sha256 is stale or incorrect")
    output_path = safe_project_path(root, source.get("output"), "schematic source output", errors)
    if output_path and output_path.suffix != ".kicad_sch":
        errors.append("schematic source output must remain a .kicad_sch path")

    ledger = dependency_records(root)
    sources = unique_map(objects(freeze.get("sources")), "id", "source", errors)
    if not sources:
        errors.append("freeze needs controlled sources")
    for source_id, item in sources.items():
        dependency_id = item.get("dependency_id")
        if dependency_id not in ledger:
            errors.append(f"source {source_id}: dependency_id is absent from docs/DEPENDENCIES.md")
        if not text(item.get("locator")) or not text(item.get("conditions")):
            errors.append(f"source {source_id}: locator and conditions are required")
        artifact = safe_project_path(root, item.get("artifact_path"), f"source {source_id} artifact_path", errors)
        if not artifact or not artifact.is_file():
            errors.append(f"source {source_id}: promoted artifact is missing")
        elif item.get("sha256") != sha256(artifact):
            errors.append(f"source {source_id}: promoted artifact sha256 is stale or incorrect")
        if dependency_id in ledger:
            row = ledger[dependency_id]
            if len(row) < 8:
                errors.append(f"source {source_id}: dependency ledger row is incomplete")
            else:
                artifact_relative = artifact.relative_to(root).as_posix() if artifact else ""
                artifact_hash = str(item.get("sha256", ""))
                if not artifact_hash or artifact_hash not in row[5]:
                    errors.append(f"source {source_id}: sha256 is not bound by the dependency ledger")
                if artifact_relative not in row[6].replace("`", ""):
                    errors.append(f"source {source_id}: artifact_path differs from the promoted ledger path")
                if "approved" not in row[7].casefold():
                    errors.append(f"source {source_id}: dependency ledger approval is missing")
        if not text(item.get("manufacturer")) or not text(item.get("document_revision")):
            errors.append(f"source {source_id}: manufacturer and document_revision are required")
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
    brief_requirement_ids = set(brief_context.get("requirements", {}))
    if set(requirements) != brief_requirement_ids:
        errors.append(
            "freeze requirements must cover the approved design brief exactly "
            f"(missing={sorted(brief_requirement_ids - set(requirements))}; "
            f"extra={sorted(set(requirements) - brief_requirement_ids)})"
        )
    for req_id, requirement in requirements.items():
        if requirement.get("status") != "satisfied" or not text(requirement.get("statement")):
            errors.append(f"requirement {req_id}: must be satisfied and have a statement")
        if not texts(requirement.get("decision_refs")):
            errors.append(f"requirement {req_id}: decision_refs are required")
        if not isinstance(requirement.get("net_refs"), list):
            errors.append(f"requirement {req_id}: net_refs must be a list")
        if not set(requirement.get("decision_refs", [])) <= set(decisions):
            errors.append(f"requirement {req_id}: references unknown decisions")
        for decision_id in requirement.get("decision_refs", []):
            if decision_id in decisions and req_id not in decisions[decision_id].get("requirement_refs", []):
                errors.append(f"requirement {req_id}: decision {decision_id} does not reciprocally reference it")
        if not set(requirement.get("net_refs", [])) <= set(context["nets"]):
            errors.append(f"requirement {req_id}: references unknown nets")
        brief_requirement = brief_context.get("requirements", {}).get(req_id)
        if brief_requirement and requirement.get("brief_statement_sha256") != hashlib.sha256(
            brief_requirement.get("statement", "").encode("utf-8")
        ).hexdigest():
            errors.append(f"requirement {req_id}: brief_statement_sha256 is stale or incorrect")
    for decision_id, decision in decisions.items():
        if not text(decision.get("rationale")) or not texts(decision.get("source_refs")):
            errors.append(f"decision {decision_id}: rationale and source_refs are required")
        if not texts(decision.get("requirement_refs")) or not set(decision.get("requirement_refs", [])) <= set(requirements):
            errors.append(f"decision {decision_id}: requirement_refs are missing or unknown")
        if not set(decision.get("source_refs", [])) <= source_ids:
            errors.append(f"decision {decision_id}: source_refs contain unknown ids")
        for req_id in decision.get("requirement_refs", []):
            if req_id in requirements and decision_id not in requirements[req_id].get("decision_refs", []):
                errors.append(f"decision {decision_id}: requirement {req_id} does not reciprocally reference it")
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
            if not text(item.get("name")) or not number(item.get("value")):
                errors.append(f"analysis {analysis_id}: every input needs name and numeric value")
            if not number(item.get("tolerance")) or item.get("tolerance", -1) < 0 or not text(item.get("unit")):
                errors.append(f"analysis {analysis_id}: every input needs tolerance and unit")
            if item.get("tolerance_kind") not in {"absolute", "relative"}:
                errors.append(f"analysis {analysis_id}: tolerance_kind must be absolute or relative")
            elif item.get("tolerance_kind") == "relative" and number(item.get("tolerance")) and item["tolerance"] > 1:
                errors.append(f"analysis {analysis_id}: relative tolerance must be between 0 and 1")
            if item.get("basis") != "guaranteed":
                errors.append(f"analysis {analysis_id}: pass cannot rely on typical or measured-only input")
            if item.get("source_ref") not in source_ids or not text(item.get("conditions")):
                errors.append(f"analysis {analysis_id}: input source and operating conditions are required")
        result = analysis.get("result")
        if not isinstance(result, dict) or not all(number(result.get(key)) for key in ("min", "nominal", "max")) or not text(result.get("unit")):
            errors.append(f"analysis {analysis_id}: result needs numeric min/max and unit")
            result = {}
        elif not result["min"] <= result["nominal"] <= result["max"]:
            errors.append(f"analysis {analysis_id}: result must satisfy min <= nominal <= max")
        if not objects(analysis.get("limits")):
            errors.append(f"analysis {analysis_id}: at least one checked limit is required")
        for limit in objects(analysis.get("limits")):
            comparator = limit.get("comparator")
            if limit.get("status") != "pass" or not text(limit.get("name")):
                errors.append(f"analysis {analysis_id}: every limit needs a name and pass status")
            if not result or limit.get("unit") != result.get("unit"):
                errors.append(f"analysis {analysis_id}: limit unit must match the result unit")
                continue
            actual_pass = False
            if comparator == "<=":
                actual_pass = number(limit.get("threshold")) and result["max"] <= limit["threshold"]
            elif comparator == ">=":
                actual_pass = number(limit.get("threshold")) and result["min"] >= limit["threshold"]
            elif comparator == "between":
                actual_pass = (
                    number(limit.get("minimum")) and number(limit.get("maximum"))
                    and limit["minimum"] <= limit["maximum"]
                    and result["min"] >= limit["minimum"] and result["max"] <= limit["maximum"]
                )
            else:
                errors.append(f"analysis {analysis_id}: unsupported limit comparator")
                continue
            if not actual_pass:
                errors.append(f"analysis {analysis_id}: declared PASS limit is not satisfied numerically")

        coverage = analysis.get("covers")
        if not isinstance(coverage, dict):
            errors.append(f"analysis {analysis_id}: covers must identify the exact design objects")
            coverage = {}
        for key in ("nets", "components", "states", "power_domains"):
            if not isinstance(coverage.get(key), list) or not all(text(item) for item in coverage.get(key, [])):
                errors.append(f"analysis {analysis_id}: covers.{key} must be a list")
        if not any(coverage.get(key) for key in ("nets", "components", "states", "power_domains")):
            errors.append(f"analysis {analysis_id}: covers cannot be empty")
        if not set(coverage.get("nets", [])) <= set(context["nets"]):
            errors.append(f"analysis {analysis_id}: covers unknown nets")
        if not set(coverage.get("components", [])) <= set(context["components"]):
            errors.append(f"analysis {analysis_id}: covers unknown components")

    guidance_records = validate_manufacturer_guidance(
        guidance, context, source_ids, set(analyses), set(requirements), errors
    )

    custom_authorizations: dict[str, dict[str, Any]] = {}
    for component_ref, record in guidance_records.items():
        resolution = record.get("user_resolution")
        if not isinstance(resolution, dict) or resolution.get("choice") != "authorize_custom_llm_design":
            continue
        approval_ref = resolution.get("approval_ref")
        if text(approval_ref):
            if approval_ref in custom_authorizations:
                errors.append(f"custom LLM authorization {approval_ref}: approval_ref must be unique per component")
            else:
                custom_authorizations[str(approval_ref)] = {
                    "component_ref": component_ref,
                    "requirement_refs": set(resolution.get("requirement_refs", [])),
                }

    linked_requirements: dict[str, set[str]] = defaultdict(set)
    for decision_id, decision in decisions.items():
        authorization_refs = decision.get("authorization_refs", [])
        if not isinstance(authorization_refs, list) or not all(text(item) for item in authorization_refs):
            errors.append(f"decision {decision_id}: authorization_refs must be a list")
            continue
        unknown = set(authorization_refs) - set(custom_authorizations)
        if unknown:
            errors.append(f"decision {decision_id}: authorization_refs contain unknown approvals {sorted(unknown)}")
        for approval_ref in set(authorization_refs) & set(custom_authorizations):
            linked_requirements[approval_ref].update(decision.get("requirement_refs", []))
    for approval_ref, authorization in custom_authorizations.items():
        missing = authorization["requirement_refs"] - linked_requirements.get(approval_ref, set())
        if missing:
            errors.append(
                f"custom LLM authorization {approval_ref}: synthesized decisions do not cover requirements {sorted(missing)}"
            )

    for name, net in context["nets"].items():
        refs = net.get("analysis_refs", [])
        if net.get("critical") is True and not set(refs) <= set(analyses):
            errors.append(f"net {name}: analysis_refs contain unknown ids")
        for ref in refs if isinstance(refs, list) else []:
            if ref in analyses and name not in analyses[ref].get("covers", {}).get("nets", []):
                errors.append(f"net {name}: analysis {ref} does not declare coverage of this net")

    domains = unique_map(objects(freeze.get("power_domains")), "id", "power domain", errors)
    if not domains:
        errors.append("freeze needs at least one complete power domain")
    covered_power_nets: set[str] = set()
    for domain_id, domain in domains.items():
        rail, ground = domain.get("rail_net"), domain.get("ground_net")
        if rail == ground and text(rail):
            errors.append(f"power domain {domain_id}: rail_net and ground_net must differ")
        if rail not in context["nets"] or ground not in context["nets"]:
            errors.append(f"power domain {domain_id}: rail_net and ground_net must exist")
        else:
            covered_power_nets.update({rail, ground})
        if not texts(domain.get("source_nodes")) or not texts(domain.get("consumers")):
            errors.append(f"power domain {domain_id}: source_nodes and consumers are required")
        elif rail in context["nets"] and not set(domain.get("source_nodes", [])) <= set(context["nets"][rail].get("nodes", [])):
            errors.append(f"power domain {domain_id}: source_nodes must belong to rail_net")
        else:
            wrong_sources = sorted(
                node for node in domain.get("source_nodes", [])
                if context["node_directions"].get(node) != "power_out"
            )
            if wrong_sources:
                errors.append(f"power domain {domain_id}: source_nodes are not power_out pins: {wrong_sources}")
        if not set(domain.get("consumers", [])) <= set(context["components"]):
            errors.append(f"power domain {domain_id}: unknown consumers")
        for consumer in domain.get("consumers", []):
            component = context["components"].get(consumer)
            if component and not any(
                pin.get("net") == rail and pin.get("direction") == "power_in"
                for pin in objects(component.get("pins"))
            ):
                errors.append(f"power domain {domain_id}: consumer {consumer} lacks a power_in pin on {rail}")
        if not text(domain.get("safe_state")):
            errors.append(f"power domain {domain_id}: safe_state is required")
        refs = domain.get("analysis_refs")
        if not texts(refs) or not set(refs) <= set(analyses):
            errors.append(f"power domain {domain_id}: analysis_refs are missing or unknown")
        kinds = {analyses[ref].get("kind") for ref in refs or [] if ref in analyses}
        if not {"power_network", "current_budget"} <= kinds:
            errors.append(f"power domain {domain_id}: needs whole-network and current-budget analyses")
        for ref in refs or []:
            if ref in analyses and domain_id not in analyses[ref].get("covers", {}).get("power_domains", []):
                errors.append(f"power domain {domain_id}: analysis {ref} does not declare coverage of this domain")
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
        for analysis_ref in item.get("analysis_refs", []):
            if analysis_ref in analyses and ref not in analyses[analysis_ref].get("covers", {}).get("components", []):
                errors.append(f"stress record {ref}: analysis {analysis_ref} does not declare coverage of this component")

    controls = unique_map(objects(freeze.get("control_signals")), "name", "control signal", errors)
    for name, control in controls.items():
        if not text(control.get("owner")) or not text(control.get("role")) or not text(control.get("safe_state")):
            errors.append(f"control signal {name}: owner, one role and safe_state are required")
        if not texts(control.get("requirement_refs")) or not set(control.get("requirement_refs", [])) <= set(requirements):
            errors.append(f"control signal {name}: requirement_refs are missing or unknown")
    states = unique_map(objects(freeze.get("operating_states")), "id", "operating state", errors)
    if not states:
        errors.append("freeze needs operating_states, including safe power-up and power-down")
    brief_scenarios = set(brief_context.get("scenarios", {}))
    if set(states) != brief_scenarios:
        errors.append(
            "operating_states must cover the approved design-brief scenarios exactly "
            f"(missing={sorted(brief_scenarios - set(states))}; extra={sorted(set(states) - brief_scenarios)})"
        )
    all_source_nodes = {node for domain in domains.values() for node in domain.get("source_nodes", [])}
    for state_id, state in states.items():
        state_controls = state.get("controls")
        rails = state.get("rails")
        if not isinstance(state_controls, dict) or set(state_controls) != set(controls):
            errors.append(f"state {state_id}: controls must cover every control signal exactly once")
        elif not all(text(value) for value in state_controls.values()):
            errors.append(f"state {state_id}: every control signal needs an explicit state")
        if not isinstance(rails, dict) or set(rails) != set(domains):
            errors.append(f"state {state_id}: rails must cover every power domain exactly once")
        elif not all(text(value) for value in rails.values()):
            errors.append(f"state {state_id}: every rail needs an explicit state")
        if not text(state.get("safe_state")) or not number(state.get("max_duration_s")) or state.get("max_duration_s", 0) <= 0:
            errors.append(f"state {state_id}: safe_state and positive max_duration_s are required")
        if not isinstance(state.get("active_sources"), list) or not isinstance(state.get("switches"), list) or not isinstance(state.get("loads"), list):
            errors.append(f"state {state_id}: active_sources, switches and loads must be lists")
        if not texts(state.get("analysis_refs")) or not set(state.get("analysis_refs", [])) <= set(analyses):
            errors.append(f"state {state_id}: valid analysis_refs are required")
        if not set(state.get("active_sources", [])) <= all_source_nodes:
            errors.append(f"state {state_id}: active_sources contain unknown power-source nodes")
        if not set(state.get("switches", [])) <= set(context["components"]):
            errors.append(f"state {state_id}: switches contain unknown components")
        if not set(state.get("loads", [])) <= set(context["components"]):
            errors.append(f"state {state_id}: loads contain unknown components")
        scenario = brief_context.get("scenarios", {}).get(state_id)
        if scenario and state.get("safe_state") != scenario.get("expected_safe_state"):
            errors.append(f"state {state_id}: safe_state differs from the approved brief scenario")
        for analysis_ref in state.get("analysis_refs", []):
            if analysis_ref in analyses and state_id not in analyses[analysis_ref].get("covers", {}).get("states", []):
                errors.append(f"state {state_id}: analysis {analysis_ref} does not declare coverage of this state")

    for analysis_id, analysis in analyses.items():
        coverage = analysis.get("covers", {})
        if not set(coverage.get("states", [])) <= set(states):
            errors.append(f"analysis {analysis_id}: covers unknown states")
        if not set(coverage.get("power_domains", [])) <= set(domains):
            errors.append(f"analysis {analysis_id}: covers unknown power domains")

    assumptions = objects(freeze.get("assumptions"))
    if not isinstance(freeze.get("assumptions"), list):
        errors.append("assumptions must be a list")
    for index, assumption in enumerate(assumptions, start=1):
        if assumption.get("status") != "accepted" or not text(assumption.get("approval_ref")):
            errors.append(f"assumption {index}: unresolved/blocking assumption prevents freeze")
    if freeze.get("open_questions") != []:
        errors.append("open_questions must be an explicit empty list")
    return {
        "sources": sources, "requirements": requirements, "decisions": decisions,
        "analyses": analyses, "domains": domains, "states": states,
        "manufacturer_guidance": guidance_records,
    }


def validate_audit_request(
    root: Path,
    request: dict[str, Any],
    freeze: dict[str, Any],
    brief_path: Path | None,
    source_path: Path | None,
    guidance_path: Path | None,
    errors: list[str],
) -> None:
    if request.get("format") != AUDIT_REQUEST_FORMAT or request.get("status") != "ready":
        errors.append("audit request must use the current format with ready status")
    for field in ("request_id", "created_at", "requested_by", "synthesis_run_id"):
        if not text(request.get(field)):
            errors.append(f"audit request needs {field}")
    if text(request.get("created_at")) and not timestamp(request.get("created_at")):
        errors.append("audit request created_at must be an ISO-8601 timestamp with timezone")
    if request.get("requested_by") != freeze.get("created_by") or request.get("synthesis_run_id") != freeze.get("synthesis_run_id"):
        errors.append("audit request author/run must match the electrical synthesis")
    expected_hashes = {
        "design_brief_sha256": sha256(brief_path) if brief_path and brief_path.is_file() else None,
        "schematic_source_sha256": sha256(source_path) if source_path and source_path.is_file() else None,
        "manufacturer_guidance_sha256": sha256(guidance_path) if guidance_path and guidance_path.is_file() else None,
        "freeze_sha256": sha256(root / FREEZE) if (root / FREEZE).is_file() else None,
    }
    for key, expected in expected_hashes.items():
        if request.get(key) != expected:
            errors.append(f"audit request {key} is stale or incorrect")
    scope = request.get("required_scope")
    if not texts(scope) or set(scope) != AUDIT_SCOPE or len(scope) != len(AUDIT_SCOPE):
        errors.append("audit request must name every required scope exactly once")


def validate_audit(
    root: Path,
    audit: dict[str, Any],
    request: dict[str, Any],
    freeze: dict[str, Any],
    brief_path: Path | None,
    source_path: Path | None,
    guidance_path: Path | None,
    errors: list[str],
) -> None:
    if audit.get("format") != AUDIT_FORMAT or audit.get("status") != "passed" or audit.get("verdict") != "pass":
        errors.append("independent audit must use the current format with status/verdict passed/pass")
    if audit.get("freeze_sha256") != sha256(root / FREEZE):
        errors.append("independent audit freeze_sha256 is stale or incorrect")
    if brief_path and brief_path.is_file() and audit.get("design_brief_sha256") != sha256(brief_path):
        errors.append("independent audit design_brief_sha256 is stale or incorrect")
    if source_path and source_path.is_file() and audit.get("schematic_source_sha256") != sha256(source_path):
        errors.append("independent audit schematic_source_sha256 is stale or incorrect")
    if guidance_path and guidance_path.is_file() and audit.get("manufacturer_guidance_sha256") != sha256(guidance_path):
        errors.append("independent audit manufacturer_guidance_sha256 is stale or incorrect")
    request_path = root / AUDIT_REQUEST
    if not request_path.is_file() or audit.get("audit_request_sha256") != sha256(request_path):
        errors.append("independent audit request hash is missing, stale or incorrect")
    if audit.get("request_id") != request.get("request_id"):
        errors.append("independent audit request_id does not match the live request")
    auditor = audit.get("auditor")
    if (
        not isinstance(auditor, dict) or not text(auditor.get("id"))
        or not text(auditor.get("audit_run_id")) or not text(auditor.get("context_id"))
        or auditor.get("kind") not in {"human", "agent"}
    ):
        errors.append("independent audit needs auditor.id, audit_run_id, context_id and kind human/agent")
        auditor = {}
    if not timestamp(audit.get("audited_at")):
        errors.append("independent audit needs an ISO-8601 audited_at timestamp with timezone")
    if (
        auditor.get("id") == freeze.get("created_by")
        or auditor.get("audit_run_id") == freeze.get("synthesis_run_id")
        or auditor.get("context_id") in {freeze.get("synthesis_run_id"), request.get("request_id"), None}
    ):
        errors.append("audit is not independent from the synthesis author/run")
    independence = audit.get("independence")
    allowed_modes = {"separate-agent-task", "separate-process", "human-review", "external-review"}
    if (
        not isinstance(independence, dict) or independence.get("declared") is not True
        or independence.get("separate_context") is not True
        or independence.get("execution_mode") not in allowed_modes
    ):
        errors.append("audit must declare independent authorship, execution mode and a separate context")
    transcript = safe_project_path(root, audit.get("transcript_path"), "audit transcript_path", errors)
    if not transcript or not transcript.is_file():
        errors.append("independent audit transcript is missing")
    elif audit.get("transcript_sha256") != sha256(transcript):
        errors.append("independent audit transcript_sha256 is stale or incorrect")

    evidence = unique_map(objects(audit.get("evidence")), "id", "audit evidence", errors)
    if not evidence:
        errors.append("independent audit needs structured evidence")
    for evidence_id, item in evidence.items():
        if item.get("kind") not in {"calculation", "trace", "inspection", "source-check", "counterexample-search"}:
            errors.append(f"audit evidence {evidence_id}: unsupported kind")
        if not text(item.get("statement")) or len(item.get("statement", "").strip()) < 30:
            errors.append(f"audit evidence {evidence_id}: statement must contain at least 30 characters")
        if not texts(item.get("reviewed_refs")):
            errors.append(f"audit evidence {evidence_id}: reviewed_refs are required")
    checks = objects(audit.get("scope_checks"))
    checked = set()
    for item in checks:
        check_id = item.get("id")
        refs = item.get("evidence_refs")
        if (
            check_id in AUDIT_SCOPE and item.get("status") == "pass"
            and text(item.get("method")) and len(item.get("method", "").strip()) >= 20
            and texts(refs) and set(refs) <= set(evidence)
        ):
            checked.add(check_id)
    if checked != AUDIT_SCOPE or len(checks) != len(AUDIT_SCOPE):
        errors.append("audit scope must PASS every required check with evidence")
    if audit.get("blocking_findings") != []:
        errors.append("audit blocking_findings must be an explicit empty list")
    reviewed = set(audit.get("reviewed_files", [])) if texts(audit.get("reviewed_files")) else set()
    required_reviewed = {
        BRIEF.as_posix(), AUDIT_REQUEST.as_posix(), FREEZE.as_posix(),
        str(freeze.get("schematic_source", "")).replace("\\", "/"),
        str(freeze.get("manufacturer_guidance", "")).replace("\\", "/"),
    }
    if not required_reviewed <= reviewed:
        errors.append("audit reviewed_files must include brief, freeze, schematic source and manufacturer guidance")


def evaluate(
    project: Path,
    *,
    write_report: bool = True,
    report_dir: Path | None = None,
    require_audit: bool = True,
) -> dict[str, Any]:
    root = project.expanduser().resolve()
    errors: list[str] = []
    freeze_path, audit_path = root / FREEZE, root / AUDIT
    brief_path = root / BRIEF
    brief = load_object(brief_path, errors, str(BRIEF))
    brief_context = validate_brief(brief, errors)
    freeze = load_object(freeze_path, errors, str(FREEZE))
    source_path = safe_project_path(root, freeze.get("schematic_source"), "schematic_source", errors) if freeze else None
    source = load_object(source_path, errors, "schematic source") if source_path else {}
    guidance_path = safe_project_path(
        root, freeze.get("manufacturer_guidance"), "manufacturer_guidance", errors
    ) if freeze else None
    guidance = load_object(guidance_path, errors, "manufacturer guidance") if guidance_path else {}
    context = validate_source(source, errors)
    counts = validate_freeze(root, freeze, source, guidance, context, brief_context, errors)
    if require_audit:
        request_path = root / AUDIT_REQUEST
        request = load_object(request_path, errors, str(AUDIT_REQUEST))
        if freeze_path.is_file():
            validate_audit_request(root, request, freeze, brief_path, source_path, guidance_path, errors)
        audit = load_object(audit_path, errors, str(AUDIT))
        if freeze_path.is_file():
            validate_audit(root, audit, request, freeze, brief_path, source_path, guidance_path, errors)
    report = {
        "format": "pcb-design-system/electrical-freeze-check/v2",
        "status": "pass" if not errors else "fail",
        "generation_authorized": require_audit and not errors,
        "pre_audit_valid": not errors,
        "design_brief_sha256": sha256(brief_path) if brief_path.is_file() else None,
        "freeze_sha256": sha256(freeze_path) if freeze_path.is_file() else None,
        "schematic_source_sha256": sha256(source_path) if source_path and source_path.is_file() else None,
        "manufacturer_guidance_sha256": sha256(guidance_path) if guidance_path and guidance_path.is_file() else None,
        "counts": {
            "components": len(context.get("components", {})), "nets": len(context.get("nets", {})),
            "requirements": len(counts.get("requirements", {})), "analyses": len(counts.get("analyses", {})),
            "power_domains": len(counts.get("domains", {})), "operating_states": len(counts.get("states", {})),
            "manufacturer_guidance": len(counts.get("manufacturer_guidance", {})),
        },
        "errors": errors,
    }
    if write_report:
        destination = (report_dir or root / "build" / "pcb-design-check").resolve()
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "electrical-freeze.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def evaluate_pre_audit(project: Path, *, write_report: bool = False) -> dict[str, Any]:
    """Validate brief, source and freeze without pretending generation is authorized."""
    return evaluate(project, write_report=write_report, require_audit=False)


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
