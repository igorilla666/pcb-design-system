from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_electrical_freeze.py"
SPEC = importlib.util.spec_from_file_location("check_electrical_freeze", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def valid_records(root: Path) -> tuple[dict, dict, dict]:
    docs = root / "docs"
    docs.mkdir(parents=True)
    sources_dir = docs / "sources"
    sources_dir.mkdir()
    source_artifact = sources_dir / "fixture-datasheet.txt"
    source_artifact.write_text("Controlled guaranteed limits and pin mapping for the fixture.\n", encoding="utf-8")
    (docs / "DEPENDENCIES.md").write_text(
        "## Dependency ledger\n\n"
        "| ID | Type | Source and provenance | Version | License | SHA-256 | Promoted repository path | User approval |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
        f"| SRC-1 | datasheet | Fixture Semiconductor controlled datasheet | 1.0 | test | {digest(source_artifact)} | "
        "`docs/sources/fixture-datasheet.txt` | approved by fixture owner |\n",
        encoding="utf-8",
    )
    brief = {
        "format": MODULE.BRIEF_FORMAT, "status": "approved",
        "original_request": "Supply one controlled load safely from a five volt source.",
        "clarifications": [],
        "requirements": [{
            "id": "REQ-1", "category": "electrical", "statement": "Supply the load safely",
            "origin": "original_request", "acceptance": {"criterion": "The load remains within its rated current."},
        }],
        "scenarios": [{
            "id": "POWERED", "name": "Powered operation", "trigger": "Five volt source is connected",
            "expected_safe_state": "remove source to disable", "requirement_refs": ["REQ-1"],
        }],
        "open_questions": [], "approved_by": "fixture-owner",
        "approved_at": "2026-07-18T10:00:00Z", "approval_kind": "human",
        "approval_ref": "fixture-approval-1",
    }
    write_json(docs / "design-brief.json", brief)
    pin = lambda number, name, net, direction: {
        "number": number, "name": name, "function": name, "datasheet_pin": number,
        "footprint_pad": number, "net": net, "no_connect": False,
        "direction": direction, "source_ref": "S1",
    }
    source = {
        "format": MODULE.SOURCE_FORMAT, "status": "frozen", "output": "fixture.kicad_sch",
        "components": [
            {
                "ref": "J1", "value": "POWER", "library_id": "Connector_Generic:Conn_01x02",
                "footprint": "Connector:Header_1x02", "electrical": True,
                "source_refs": ["S1"], "stress_exempt_reason": "passive rated connector",
                "pins": [pin("1", "VDD", "VDD", "power_out"), pin("2", "GND", "GND", "power_out")],
            },
            {
                "ref": "U1", "value": "LOAD", "library_id": "Fixture:Load",
                "footprint": "Fixture:Load_2Pin", "electrical": True, "source_refs": ["S1"],
                "pins": [pin("1", "VDD", "VDD", "power_in"), pin("2", "GND", "GND", "power_in")],
            },
        ],
        "nets": [
            {
                "name": "VDD", "nodes": ["J1.1", "U1.1"], "driver_policy": "power",
                "driver_nodes": ["J1.1"], "critical": True, "requirement_refs": ["REQ-1"],
                "safe_state": "0 V when disabled", "analysis_refs": ["A-PWR", "A-CUR"],
                "ownership": "J1 source",
            },
            {
                "name": "GND", "nodes": ["J1.2", "U1.2"], "driver_policy": "power",
                "driver_nodes": ["J1.2"], "critical": True, "requirement_refs": ["REQ-1"],
                "safe_state": "common reference", "analysis_refs": ["A-PWR", "A-CUR"],
                "ownership": "J1 source",
            },
        ],
    }
    write_json(docs / "schematic-source.json", source)
    guidance = {
        "format": MODULE.GUIDANCE_FORMAT,
        "status": "reviewed",
        "reviewed_by": "synth-agent",
        "reviewed_at": "2026-07-18T10:30:00Z",
        "components": [
            {
                "ref": "J1", "component_value": "POWER",
                "manufacturer": "Fixture Semiconductor", "mpn": "FX-POWER",
                "search": {
                    "official_sources_checked": ["S1"],
                    "scope": sorted(MODULE.GUIDANCE_SEARCH_SCOPE),
                    "outcome": "no_applicable_guidance",
                    "reference_design": {
                        "status": "not_found",
                        "checked_locations": ["Fixture Semiconductor product page and design resources"],
                    },
                },
                "user_resolution": {
                    "status": "approved", "choice": "authorize_custom_llm_design",
                    "approved_by": "fixture-owner", "approved_at": "2026-07-18T10:25:00Z",
                    "approval_kind": "human", "approval_ref": "fixture-approval-custom-1",
                    "custom_design_constraints": "Use only the connector ratings and the frozen five volt safety requirements.",
                    "requirement_refs": ["REQ-1"],
                },
                "recommendations": [], "deviations": [],
                "no_guidance_reason": "The official connector source contains ratings and pin data but no applicable circuit topology.",
            },
            {
                "ref": "U1", "component_value": "LOAD",
                "manufacturer": "Fixture Semiconductor", "mpn": "FX-LOAD",
                "search": {
                    "official_sources_checked": ["S1"],
                    "scope": sorted(MODULE.GUIDANCE_SEARCH_SCOPE),
                    "outcome": "guidance_found",
                    "reference_design": {
                        "status": "found", "source_refs": ["S1"],
                        "checked_locations": ["datasheet section 2, typical application"],
                    },
                },
                "recommendations": [{
                    "id": "REC-U1-1", "category": "topology",
                    "statement": "Use a bounded five volt source and a common return.",
                    "conditions": "Fixture load operated over its full rated temperature range.",
                    "source_ref": "S1", "locator": "datasheet section 2, typical application",
                    "decision": "adopted", "implementation_note": "The frozen VDD/GND topology follows the official application.",
                }],
                "deviations": [],
            },
        ],
    }
    write_json(docs / "manufacturer-guidance.json", guidance)
    analysis = lambda identifier, kind: {
        "id": identifier, "kind": kind, "status": "pass", "expression": "V / R",
        "inputs": [{
            "name": "source voltage", "value": 5.0, "tolerance": 0.05, "unit": "V",
            "tolerance_kind": "relative", "basis": "guaranteed", "source_ref": "S1",
            "conditions": "full temperature range",
        }],
        "result": {"min": 0.0, "nominal": 0.01, "max": 0.02, "unit": "A"},
        "limits": [{
            "name": "source current", "comparator": "<=", "threshold": 0.1,
            "unit": "A", "status": "pass",
        }],
        "covers": {
            "nets": ["VDD", "GND"], "components": ["U1"], "states": ["POWERED"],
            "power_domains": ["PD-1"],
        },
    }
    freeze = {
        "format": MODULE.FREEZE_FORMAT, "status": "frozen", "created_by": "synth-agent",
        "synthesis_run_id": "synthesis-001", "design_brief": "docs/design-brief.json",
        "design_brief_sha256": digest(docs / "design-brief.json"),
        "schematic_source": "docs/schematic-source.json",
        "schematic_source_sha256": digest(docs / "schematic-source.json"),
        "manufacturer_guidance": "docs/manufacturer-guidance.json",
        "manufacturer_guidance_sha256": digest(docs / "manufacturer-guidance.json"),
        "human_summary": "A controlled five volt source powers one bounded load with a defined safe disabled state.",
        "sources": [{
            "id": "S1", "dependency_id": "SRC-1", "locator": "datasheet section 1",
            "conditions": "guaranteed limits", "artifact_path": "docs/sources/fixture-datasheet.txt",
            "sha256": digest(source_artifact), "manufacturer": "Fixture Semiconductor",
            "document_revision": "1.0",
        }],
        "requirements": [{
            "id": "REQ-1", "statement": "Supply the load safely", "status": "satisfied",
            "decision_refs": ["DEC-1"], "net_refs": ["VDD", "GND"],
            "brief_statement_sha256": hashlib.sha256(b"Supply the load safely").hexdigest(),
        }],
        "decisions": [{
            "id": "DEC-1", "rationale": "Use the controlled five volt input",
            "requirement_refs": ["REQ-1"], "source_refs": ["S1"],
            "authorization_refs": ["fixture-approval-custom-1"],
        }],
        "analyses": [analysis("A-PWR", "power_network"), analysis("A-CUR", "current_budget")],
        "power_domains": [{
            "id": "PD-1", "rail_net": "VDD", "ground_net": "GND", "source_nodes": ["J1.1"],
            "consumers": ["U1"], "safe_state": "disabled and discharged",
            "analysis_refs": ["A-PWR", "A-CUR"],
        }],
        "component_stress": [{
            "ref": "U1", "status": "pass", "analysis_refs": ["A-PWR", "A-CUR"], "source_refs": ["S1"],
        }],
        "control_signals": [],
        "operating_states": [{
            "id": "POWERED", "controls": {}, "rails": {"PD-1": "5 V"},
            "active_sources": ["J1.1"], "switches": [], "loads": ["U1"],
            "safe_state": "remove source to disable", "max_duration_s": 3600,
            "analysis_refs": ["A-PWR", "A-CUR"],
        }],
        "assumptions": [], "open_questions": [],
    }
    write_json(docs / "electrical-freeze.json", freeze)
    request = {
        "format": MODULE.AUDIT_REQUEST_FORMAT, "status": "ready", "request_id": "request-001",
        "created_at": "2026-07-18T11:00:00Z", "requested_by": "synth-agent",
        "synthesis_run_id": "synthesis-001", "design_brief_sha256": digest(docs / "design-brief.json"),
        "schematic_source_sha256": digest(docs / "schematic-source.json"),
        "manufacturer_guidance_sha256": digest(docs / "manufacturer-guidance.json"),
        "freeze_sha256": digest(docs / "electrical-freeze.json"),
        "required_scope": sorted(MODULE.AUDIT_SCOPE), "instructions": "Try to falsify all required claims.",
    }
    write_json(docs / "electrical-freeze-audit-request.json", request)
    transcript = docs / "audits" / "audit-002.md"
    transcript.parent.mkdir()
    transcript.write_text("Independent audit transcript with calculations, traces, and attempted counterexamples.\n", encoding="utf-8")
    evidence = [
        {
            "id": f"E-{index}", "kind": "inspection",
            "statement": f"Independent inspection verified {scope} against every referenced live record.",
            "reviewed_refs": [scope, "REQ-1", "A-PWR", "A-CUR"],
        }
        for index, scope in enumerate(sorted(MODULE.AUDIT_SCOPE), start=1)
    ]
    audit = {
        "format": MODULE.AUDIT_FORMAT, "status": "passed", "verdict": "pass",
        "request_id": "request-001",
        "audit_request_sha256": digest(docs / "electrical-freeze-audit-request.json"),
        "design_brief_sha256": digest(docs / "design-brief.json"),
        "freeze_sha256": digest(docs / "electrical-freeze.json"),
        "schematic_source_sha256": digest(docs / "schematic-source.json"),
        "manufacturer_guidance_sha256": digest(docs / "manufacturer-guidance.json"),
        "audited_at": "2026-07-18T12:00:00Z",
        "auditor": {
            "id": "audit-agent", "audit_run_id": "audit-002", "context_id": "context-002", "kind": "agent",
        },
        "independence": {
            "declared": True, "separate_context": True, "execution_mode": "separate-agent-task",
        },
        "transcript_path": "docs/audits/audit-002.md", "transcript_sha256": digest(transcript),
        "evidence": evidence,
        "scope_checks": [
            {
                "id": item, "status": "pass",
                "method": f"Attempted to falsify {item} using the frozen records.",
                "evidence_refs": [f"E-{index}"],
            }
            for index, item in enumerate(sorted(MODULE.AUDIT_SCOPE), start=1)
        ],
        "blocking_findings": [],
        "reviewed_files": [
            "docs/design-brief.json", "docs/electrical-freeze-audit-request.json",
            "docs/electrical-freeze.json", "docs/schematic-source.json",
            "docs/manufacturer-guidance.json",
        ],
    }
    write_json(docs / "electrical-freeze-audit.json", audit)
    return source, freeze, audit


def reseal(root: Path, source: dict, freeze: dict, audit: dict) -> None:
    docs = root / "docs"
    write_json(docs / "schematic-source.json", source)
    freeze["design_brief_sha256"] = digest(docs / "design-brief.json")
    freeze["schematic_source_sha256"] = digest(docs / "schematic-source.json")
    freeze["manufacturer_guidance_sha256"] = digest(docs / "manufacturer-guidance.json")
    write_json(docs / "electrical-freeze.json", freeze)
    request_path = docs / "electrical-freeze-audit-request.json"
    request = json.loads(request_path.read_text(encoding="utf-8"))
    request["design_brief_sha256"] = digest(docs / "design-brief.json")
    request["schematic_source_sha256"] = digest(docs / "schematic-source.json")
    request["manufacturer_guidance_sha256"] = digest(docs / "manufacturer-guidance.json")
    request["freeze_sha256"] = digest(docs / "electrical-freeze.json")
    write_json(request_path, request)
    audit["audit_request_sha256"] = digest(request_path)
    audit["design_brief_sha256"] = digest(docs / "design-brief.json")
    audit["freeze_sha256"] = digest(docs / "electrical-freeze.json")
    audit["schematic_source_sha256"] = digest(docs / "schematic-source.json")
    audit["manufacturer_guidance_sha256"] = digest(docs / "manufacturer-guidance.json")
    write_json(docs / "electrical-freeze-audit.json", audit)


class ElectricalFreezeTests(unittest.TestCase):
    def evaluate(self, root: Path) -> dict:
        return MODULE.evaluate(root, write_report=False)

    def test_complete_freeze_and_independent_audit_authorize_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            report = self.evaluate(root)
        self.assertTrue(report["generation_authorized"], report["errors"])

    def test_cli_authorizes_only_a_complete_live_record(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            completed = subprocess.run(
                [sys.executable, str(SCRIPT), str(root)],
                text=True,
                capture_output=True,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("GENERATION AUTHORIZED", completed.stdout)

    def test_missing_manufacturer_guidance_blocks_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            (root / "docs" / "manufacturer-guidance.json").unlink()
            report = self.evaluate(root)
        self.assertFalse(report["generation_authorized"])
        self.assertTrue(any("manufacturer guidance" in error for error in report["errors"]))

    def test_every_component_needs_manufacturer_guidance_review(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"] = [item for item in guidance["components"] if item["ref"] != "U1"]
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("inventory is not bijective" in error and "U1" in error for error in report["errors"]))

    def test_manufacturer_search_must_cover_all_official_guidance_types(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"][1]["search"]["scope"].remove("reference_designs")
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("every required official-source scope" in error for error in report["errors"]))

    def test_missing_reference_design_requires_explicit_human_choice(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"][0].pop("user_resolution")
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("explicit human choice is required" in error for error in report["errors"]))

    def test_custom_llm_choice_needs_constraints_and_valid_requirements(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            resolution = guidance["components"][0]["user_resolution"]
            resolution["custom_design_constraints"] = "too short"
            resolution["requirement_refs"] = ["REQ-UNKNOWN"]
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("specific constraints" in error for error in report["errors"]))
        self.assertTrue(any("valid approved requirement_refs" in error for error in report["errors"]))

    def test_synthesized_decision_must_cite_pre_synthesis_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["decisions"][0]["authorization_refs"] = []
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("synthesized decisions do not cover requirements" in error for error in report["errors"]))

    def test_provided_reference_design_must_be_a_controlled_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            resolution = guidance["components"][0]["user_resolution"]
            resolution["choice"] = "provided_reference_design"
            resolution["provided_source_ref"] = "S-UNKNOWN"
            resolution.pop("custom_design_constraints")
            resolution.pop("requirement_refs")
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("not a controlled freeze source" in error for error in report["errors"]))

    def test_deviation_from_manufacturer_guidance_needs_verified_analysis(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"][1]["recommendations"][0]["decision"] = "deviated"
            guidance["components"][1]["recommendations"][0].pop("implementation_note")
            guidance["components"][1]["deviations"] = [{
                "id": "DEV-U1-1", "recommendation_ref": "REC-U1-1",
                "change": "Use a different return topology", "reason": "Mechanical constraint",
                "analysis_refs": [], "status": "proposed", "validation_evidence": "not yet tested",
            }]
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("valid worst-case analysis_refs" in error for error in report["errors"]))
        self.assertTrue(any("must be verified" in error for error in report["errors"]))

    def test_editing_guidance_after_audit_invalidates_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"][1]["recommendations"][0]["implementation_note"] += " Changed later."
            write_json(path, guidance)
            report = self.evaluate(root)
        self.assertTrue(any("manufacturer_guidance_sha256" in error for error in report["errors"]))

    def test_missing_local_power_rail_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            source["components"][1]["pins"][0]["net"] = "LOCAL_VDD"
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertFalse(report["generation_authorized"])
        self.assertTrue(any("LOCAL_VDD" in error for error in report["errors"]))

    def test_power_source_must_be_a_power_output_pin(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            source["components"][0]["pins"][0]["direction"] = "power_in"
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("driver direction is incompatible" in error for error in report["errors"]))

    def test_power_domain_consumer_must_touch_its_rail(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["power_domains"][0]["consumers"] = ["J1"]
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("lacks a power_in pin" in error for error in report["errors"]))

    def test_nonexistent_negative_rail_part_breaks_stress_bijection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["component_stress"].append({
                "ref": "C-negative", "status": "pass", "analysis_refs": ["A-PWR"], "source_refs": ["S1"],
            })
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("inventory is not bijective" in error and "C-negative" in error for error in report["errors"]))

    def test_omitted_transistor_pad_contract_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            del source["components"][1]["pins"][0]["footprint_pad"]
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("footprint_pad" in error for error in report["errors"]))

    def test_typical_or_measured_value_cannot_prove_worst_case(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["analyses"][0]["inputs"][0]["basis"] = "typical"
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("typical or measured-only" in error for error in report["errors"]))

    def test_inverted_numeric_result_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["analyses"][0]["result"] = {"min": 10.0, "nominal": 0.0, "max": -10.0, "unit": "A"}
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("min <= nominal <= max" in error for error in report["errors"]))

    def test_limit_without_numeric_threshold_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            del freeze["analyses"][0]["limits"][0]["threshold"]
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("not satisfied numerically" in error for error in report["errors"]))

    def test_analysis_cannot_claim_unrelated_net_coverage(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["analyses"][0]["covers"]["nets"] = []
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("does not declare coverage" in error for error in report["errors"]))

    def test_local_stress_calculation_cannot_replace_whole_power_network(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["analyses"][0]["kind"] = "stress"
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("whole-network" in error for error in report["errors"]))

    def test_incomplete_state_table_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["operating_states"][0]["rails"] = {}
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("rails must cover every power domain" in error for error in report["errors"]))

    def test_every_approved_brief_scenario_needs_a_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            brief_path = root / "docs" / "design-brief.json"
            brief = json.loads(brief_path.read_text(encoding="utf-8"))
            brief["scenarios"].append({
                "id": "POWER_DOWN", "name": "Power down", "trigger": "Source is removed",
                "expected_safe_state": "all rails discharged", "requirement_refs": ["REQ-1"],
            })
            write_json(brief_path, brief)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("missing=['POWER_DOWN']" in error for error in report["errors"]))

    def test_freeze_cannot_omit_an_approved_brief_requirement(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["requirements"] = []
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("approved design brief exactly" in error for error in report["errors"]))

    def test_stale_promoted_datasheet_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            (root / "docs" / "sources" / "fixture-datasheet.txt").write_text("changed\n", encoding="utf-8")
            report = self.evaluate(root)
        self.assertTrue(any("artifact sha256 is stale" in error for error in report["errors"]))

    def test_source_hash_must_also_match_dependency_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            artifact = root / "docs" / "sources" / "fixture-datasheet.txt"
            artifact.write_text("replacement source\n", encoding="utf-8")
            freeze["sources"][0]["sha256"] = digest(artifact)
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("not bound by the dependency ledger" in error for error in report["errors"]))

    def test_blocking_assumption_is_not_a_freeze(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            freeze["assumptions"] = [{"id": "A1", "status": "blocking", "statement": "TL431 stability unknown"}]
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertTrue(any("unresolved/blocking assumption" in error for error in report["errors"]))

    def test_self_audit_cannot_authorize_generation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _source, _freeze, audit = valid_records(root)
            audit["auditor"]["id"] = "synth-agent"
            write_json(root / "docs" / "electrical-freeze-audit.json", audit)
            report = self.evaluate(root)
        self.assertTrue(any("not independent" in error for error in report["errors"]))

    def test_meaningless_audit_evidence_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _source, _freeze, audit = valid_records(root)
            audit["evidence"][0]["statement"] = "ok"
            write_json(root / "docs" / "electrical-freeze-audit.json", audit)
            report = self.evaluate(root)
        self.assertTrue(any("at least 30 characters" in error for error in report["errors"]))

    def test_changed_audit_transcript_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            (root / "docs" / "audits" / "audit-002.md").write_text("rewritten after sealing\n", encoding="utf-8")
            report = self.evaluate(root)
        self.assertTrue(any("transcript_sha256 is stale" in error for error in report["errors"]))

    def test_edit_after_audit_invalidates_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _source, freeze, _audit = valid_records(root)
            freeze["human_summary"] += " Changed after audit."
            write_json(root / "docs" / "electrical-freeze.json", freeze)
            report = self.evaluate(root)
        self.assertTrue(any("freeze_sha256 is stale" in error for error in report["errors"]))


if __name__ == "__main__":
    unittest.main()
