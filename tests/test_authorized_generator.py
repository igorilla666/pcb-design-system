from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_electrical_freeze import valid_records
except ModuleNotFoundError:  # unittest discovery imports modules directly from tests/
    from test_electrical_freeze import valid_records


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
RUNNER = SCRIPTS / "run_authorized_generator.py"


def write_manifest(root: Path, paths: list[Path]) -> None:
    entries = [{
        "path": path.relative_to(root).as_posix(), "purpose": "test tool", "status": "approved",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "review_evidence": "regression fixture",
    } for path in paths]
    (root / "docs" / "tooling-manifest.json").write_text(json.dumps({"tools": entries}), encoding="utf-8")


class AuthorizedGeneratorTests(unittest.TestCase):
    def test_blocked_gate_never_invokes_generator(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            (root / "docs" / "electrical-freeze-audit.json").unlink()
            generator = root / "tools" / "pcb_design" / "generators" / "make.py"
            generator.parent.mkdir(parents=True)
            marker = root / "generator-ran.txt"
            generator.write_text(f"from pathlib import Path\nPath({str(marker)!r}).write_text('ran')\n", encoding="utf-8")
            completed = subprocess.run(
                [sys.executable, str(RUNNER), str(root), "--", sys.executable, str(generator)],
                check=False, capture_output=True, text=True,
            )
            marker_exists = marker.exists()
        self.assertNotEqual(completed.returncode, 0)
        self.assertFalse(marker_exists)
        self.assertIn("BLOCKED", completed.stdout)

    def test_failed_generator_rolls_back_new_kicad_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            tools = root / "tools" / "pcb_design"
            tools.mkdir(parents=True)
            checker = tools / "check_electrical_freeze.py"
            shutil.copy2(SCRIPTS / "check_electrical_freeze.py", checker)
            generator = tools / "generators" / "make.py"
            generator.parent.mkdir()
            generator.write_text(
                "from pathlib import Path\n"
                "from check_electrical_freeze import require_generation_authorized\n"
                "require_generation_authorized(Path.cwd())\n"
                "Path('fixture.kicad_sch').write_text('partial', encoding='utf-8')\n"
                "raise SystemExit(2)\n",
                encoding="utf-8",
            )
            write_manifest(root, [checker, generator])
            completed = subprocess.run(
                [sys.executable, str(RUNNER), str(root), "--", sys.executable, str(generator)],
                check=False, capture_output=True, text=True,
            )
            output_exists = (root / "fixture.kicad_sch").exists()
            report = json.loads((root / "build" / "pcb-design-check" / "authorized-generation.json").read_text())
        self.assertNotEqual(completed.returncode, 0)
        self.assertFalse(output_exists)
        self.assertTrue(report["rolled_back"])


if __name__ == "__main__":
    unittest.main()
