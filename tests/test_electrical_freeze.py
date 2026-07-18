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
    (docs / "DEPENDENCIES.md").write_text(
        "## Dependency ledger\n\n| ID | Source |\n| --- | --- |\n| SRC-1 | controlled datasheet |\n",
        encoding="utf-8",
    )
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
    analysis = lambda identifier, kind: {
        "id": identifier, "kind": kind, "status": "pass", "expression": "V / R",
        "inputs": [{
            "name": "source voltage", "value": 5.0, "tolerance": 0.05, "unit": "V",
            "basis": "guaranteed", "source_ref": "S1", "conditions": "full temperature range",
        }],
        "result": {"min": 0.0, "max": 0.02, "unit": "A"},
        "limits": [{"name": "source current", "limit": 0.1, "unit": "A", "status": "pass"}],
    }
    freeze = {
        "format": MODULE.FREEZE_FORMAT, "status": "frozen", "created_by": "synth-agent",
        "synthesis_run_id": "synthesis-001", "schematic_source": "docs/schematic-source.json",
        "schematic_source_sha256": digest(docs / "schematic-source.json"),
        "human_summary": "A controlled five volt source powers one bounded load with a defined safe disabled state.",
        "sources": [{"id": "S1", "dependency_id": "SRC-1", "locator": "datasheet section 1", "conditions": "guaranteed limits"}],
        "requirements": [{
            "id": "REQ-1", "statement": "Supply the load safely", "status": "satisfied",
            "decision_refs": ["DEC-1"], "net_refs": ["VDD", "GND"],
        }],
        "decisions": [{
            "id": "DEC-1", "rationale": "Use the controlled five volt input",
            "requirement_refs": ["REQ-1"], "source_refs": ["S1"],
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
    audit = {
        "format": MODULE.AUDIT_FORMAT, "status": "passed", "verdict": "pass",
        "freeze_sha256": digest(docs / "electrical-freeze.json"),
        "schematic_source_sha256": digest(docs / "schematic-source.json"),
        "audited_at": "2026-07-18T12:00:00Z",
        "auditor": {"id": "audit-agent", "audit_run_id": "audit-002", "kind": "agent"},
        "independence": {"declared": True, "separate_context": True},
        "scope_checks": [
            {"id": item, "status": "pass", "evidence": f"checked {item}"}
            for item in sorted(MODULE.AUDIT_SCOPE)
        ],
        "blocking_findings": [],
        "reviewed_files": ["docs/electrical-freeze.json", "docs/schematic-source.json"],
    }
    write_json(docs / "electrical-freeze-audit.json", audit)
    return source, freeze, audit


def reseal(root: Path, source: dict, freeze: dict, audit: dict) -> None:
    docs = root / "docs"
    write_json(docs / "schematic-source.json", source)
    freeze["schematic_source_sha256"] = digest(docs / "schematic-source.json")
    write_json(docs / "electrical-freeze.json", freeze)
    audit["freeze_sha256"] = digest(docs / "electrical-freeze.json")
    audit["schematic_source_sha256"] = digest(docs / "schematic-source.json")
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

    def test_missing_local_power_rail_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            source["components"][1]["pins"][0]["net"] = "LOCAL_VDD"
            reseal(root, source, freeze, audit)
            report = self.evaluate(root)
        self.assertFalse(report["generation_authorized"])
        self.assertTrue(any("LOCAL_VDD" in error for error in report["errors"]))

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
