import importlib.util
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_pcb_review.py"
SPEC = importlib.util.spec_from_file_location("generate_pcb_review", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(MODULE)


class PcbReviewToolTests(unittest.TestCase):
    @staticmethod
    def tree_hash(root: Path) -> str:
        digest = hashlib.sha256()
        for path in sorted(item for item in root.rglob("*") if item.is_file()):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(b"\0")
            digest.update(path.read_bytes())
            digest.update(b"\0")
        return digest.hexdigest()

    def test_external_artifacts_are_pinned(self) -> None:
        lock = json.loads((ROOT / "dependencies" / "pcb-review-tools.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["tools"]["interactive_html_bom"]["version"], "2.11.2")
        self.assertEqual(lock["tools"]["pcbdraw"]["version"], "1.2.0")
        for name in ("interactive_html_bom", "pcbdraw"):
            record = lock["tools"][name]
            self.assertRegex(record["artifact_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(record["license"], "MIT")
            self.assertRegex(record["source_commit"], r"^[0-9a-f]{40}$")
            promoted = ROOT / record["promoted_path"]
            self.assertEqual(self.tree_hash(promoted), record["promoted_tree_sha256"])

    def test_runtime_uses_vendored_code_not_installed_projects(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("third_party", source)
        self.assertIn("pcbdraw_renderer", source)
        self.assertNotIn("importlib.metadata.version('pcbdraw')", source)

    def test_initialized_project_contains_review_code_and_wrappers(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "project"
            result = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "init_project.py"), "Review fixture", str(target), "--no-git"],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((target / "tools" / "pcb_design" / "generate_pcb_review.py").is_file())
            self.assertTrue((target / "tools" / "pcb_design" / "resolve_manufacturer_guidance.py").is_file())
            self.assertTrue((target / "third_party" / "interactive_html_bom" / "LICENSE").is_file())
            self.assertTrue((target / "third_party" / "pcbdraw" / "pcbdraw_renderer.py").is_file())

    def test_board_selection_is_explicit_when_ambiguous(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "a.kicad_pcb").write_text("a", encoding="utf-8")
            (root / "b.kicad_pcb").write_text("b", encoding="utf-8")
            with self.assertRaisesRegex(MODULE.ReviewError, "pass --board"):
                MODULE.find_board(root, None)

    def test_version_mismatch_is_rejected(self) -> None:
        with self.assertRaisesRegex(MODULE.ReviewError, "version mismatch"):
            MODULE.require_version("PcbDraw, version 1.1.2", "1.2.0", "PcbDraw")

    def test_artifact_validation_records_hash(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            artifact = Path(temporary) / "front.png"
            artifact.write_bytes(b"\x89PNG\r\n\x1a\n")
            result = MODULE.validate_artifact(artifact, b"\x89PNG")
            self.assertEqual(result["path"], "front.png")
            self.assertEqual(len(result["sha256"]), 64)

    def test_ibom_input_comes_from_kicad_position_export_and_xml_fields(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            positions = root / "positions.csv"
            positions.write_text(
                'Ref,Val,Package,PosX,PosY,Rot,Side\n"U1","MCU","DIP-8",10.5,-2.0,90,top\n',
                encoding="utf-8",
            )
            fields = root / "netlist.xml"
            fields.write_text(
                '<export><components><comp ref="U1"><fields><field name="MPN">ABC123</field>'
                '</fields></comp></components></export>', encoding="utf-8",
            )
            output = root / "ibom-input.json"
            count = MODULE.build_ibom_input(positions, output, root / "board.kicad_pcb", fields)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(count, 1)
            self.assertEqual(data["components"][0]["extra_fields"]["MPN"], "ABC123")
            self.assertEqual(data["pcbdata"]["footprints"][0]["layer"], "F")


if __name__ == "__main__":
    unittest.main()
