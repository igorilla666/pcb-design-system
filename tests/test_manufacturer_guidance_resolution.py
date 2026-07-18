from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_electrical_freeze import MODULE, reseal, valid_records, write_json
except ImportError:
    from test_electrical_freeze import MODULE, reseal, valid_records, write_json


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "resolve_manufacturer_guidance.py"


class ManufacturerGuidanceResolutionTests(unittest.TestCase):
    def prepare_pending(self, root: Path) -> Path:
        valid_records(root)
        path = root / "docs" / "manufacturer-guidance.json"
        guidance = json.loads(path.read_text(encoding="utf-8"))
        guidance["components"][0].pop("user_resolution")
        path.write_text(json.dumps(guidance, indent=2) + "\n", encoding="utf-8")
        return path

    def run_resolver(self, root: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), str(root), *arguments],
            text=True, input="", capture_output=True, check=False,
        )

    def test_noninteractive_check_warns_and_does_not_choose_for_the_user(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.prepare_pending(root)
            before = path.read_bytes()
            completed = self.run_resolver(root)
            after = path.read_bytes()
        self.assertEqual(completed.returncode, 2)
        self.assertIn("USER DECISION REQUIRED", completed.stdout)
        self.assertEqual(before, after)

    def test_records_explicit_custom_llm_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.prepare_pending(root)
            completed = self.run_resolver(
                root, "--ref", "J1", "--choice", "authorize-custom-llm-design",
                "--approved-by", "project-owner", "--approval-ref", "decision-log-7",
                "--constraints", "Respect all frozen voltage, current, temperature and safe-state requirements.",
                "--requirement-ref", "REQ-1",
            )
            guidance = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        resolution = guidance["components"][0]["user_resolution"]
        self.assertEqual(resolution["choice"], "authorize_custom_llm_design")
        self.assertEqual(resolution["approval_kind"], "human")
        self.assertEqual(resolution["requirement_refs"], ["REQ-1"])
        self.assertEqual(guidance["status"], "draft")
        self.assertIsNone(guidance["reviewed_at"])

    def test_records_a_supplied_controlled_reference_design(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.prepare_pending(root)
            completed = self.run_resolver(
                root, "--ref", "J1", "--choice", "provide-reference-design",
                "--approved-by", "project-owner", "--approval-ref", "decision-log-8",
                "--source-ref", "S1",
            )
            guidance = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(guidance["components"][0]["user_resolution"]["provided_source_ref"], "S1")

    def test_unknown_reference_source_is_rejected_atomically(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.prepare_pending(root)
            before = path.read_bytes()
            completed = self.run_resolver(
                root, "--ref", "J1", "--choice", "provide-reference-design",
                "--approved-by", "project-owner", "--approval-ref", "decision-log-9",
                "--source-ref", "S-UNKNOWN",
            )
            after = path.read_bytes()
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(before, after)

    def test_custom_choice_precedes_synthesis_and_later_authorizes_linked_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, freeze, audit = valid_records(root)
            path = root / "docs" / "manufacturer-guidance.json"
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["components"][0].pop("user_resolution")
            write_json(path, guidance)
            (root / "docs" / "electrical-freeze.json").unlink()

            completed = self.run_resolver(
                root, "--ref", "J1", "--choice", "authorize-custom-llm-design",
                "--approved-by", "project-owner", "--approval-ref", "fixture-approval-custom-1",
                "--constraints", "Respect all approved voltage, current, temperature and safe-state requirements.",
                "--requirement-ref", "REQ-1",
            )
            guidance = json.loads(path.read_text(encoding="utf-8"))
            guidance["status"] = "reviewed"
            guidance["reviewed_by"] = "synth-agent"
            guidance["reviewed_at"] = "2026-07-19T10:30:00Z"
            write_json(path, guidance)
            reseal(root, source, freeze, audit)
            report = MODULE.evaluate(root, write_report=False)

        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertTrue(report["generation_authorized"], report["errors"])


if __name__ == "__main__":
    unittest.main()
