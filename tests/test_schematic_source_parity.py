from __future__ import annotations

import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from check_electrical_freeze import SOURCE_FORMAT  # noqa: E402
from check_schematic_source_parity import compare  # noqa: E402


def records() -> tuple[dict, dict]:
    source = {
        "format": SOURCE_FORMAT, "status": "frozen",
        "components": [
            {"ref": "R1", "value": "10k", "footprint": "Resistor_SMD:R_0603", "library_id": "Device:R"},
            {"ref": "U1", "value": "MCU", "footprint": "Package_QFP:LQFP-48", "library_id": "MCU:Chip"},
        ],
        "nets": [{"name": "+3V3", "nodes": ["R1.1", "U1.1"]}],
    }
    manifest = {
        "format": "pcb-design-system/electrical-manifest/v1",
        "components": [
            {"ref": "R1", "value": "10k", "footprint": "Resistor_SMD:R_0603", "lib_id": "Device:R"},
            {"ref": "U1", "value": "MCU", "footprint": "Package_QFP:LQFP-48", "lib_id": "MCU:Chip"},
        ],
        "nets": [{"name": "+3V3", "nodes": [{"ref": "R1", "pin": "1"}, {"ref": "U1", "pin": "1"}]}],
    }
    return source, manifest


class SchematicSourceParityTests(unittest.TestCase):
    def test_exact_source_and_generated_manifest_pass(self) -> None:
        source, manifest = records()
        self.assertEqual(compare(source, manifest), [])

    def test_missing_generated_connection_fails(self) -> None:
        source, manifest = records()
        manifest["nets"][0]["nodes"] = manifest["nets"][0]["nodes"][1:]
        errors = compare(source, manifest)
        self.assertTrue(any("nodes differ" in item and "R1.1" in item for item in errors))

    def test_component_identity_drift_fails(self) -> None:
        source, manifest = records()
        manifest["components"][0]["footprint"] = "Resistor_SMD:R_0805"
        errors = compare(source, manifest)
        self.assertTrue(any("footprint differs" in item for item in errors))


if __name__ == "__main__":
    unittest.main()
