from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SCRIPT = SCRIPTS / "check_tool_policy.py"


class ToolPolicyTests(unittest.TestCase):
    def make_project(self, root: Path, *, status: str = "approved", valid_hash: bool = True) -> None:
        tool = root / "tools" / "pcb_design" / "example.py"
        tool.parent.mkdir(parents=True)
        tool.write_text("print('ok')\n", encoding="utf-8")
        digest = hashlib.sha256(tool.read_bytes()).hexdigest() if valid_hash else "bad"
        docs = root / "docs"
        docs.mkdir()
        (docs / "tooling-manifest.json").write_text(json.dumps({"tools": [{
            "path": "tools/pcb_design/example.py", "purpose": "test", "status": status,
            "sha256": digest, "review_evidence": "test review",
        }]}), encoding="utf-8")

    def run_policy(self, root: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, str(SCRIPT), str(root)], check=False, capture_output=True, text=True)

    def make_generator(self, root: Path, guarded: bool) -> None:
        tool = root / "tools" / "pcb_design" / "generators" / "make_schematic.py"
        tool.parent.mkdir(parents=True)
        source = "def main(project):\n    open('design.kicad_sch', 'w')\n"
        if guarded:
            source = (
                "from check_electrical_freeze import require_generation_authorized\n\n"
                "def main(project):\n    require_generation_authorized(project)\n    open('design.kicad_sch', 'w')\n"
            )
        tool.write_text(source, encoding="utf-8")
        docs = root / "docs"
        docs.mkdir()
        (docs / "tooling-manifest.json").write_text(json.dumps({"tools": [{
            "path": "tools/pcb_design/generators/make_schematic.py", "purpose": "test generator",
            "status": "approved", "sha256": hashlib.sha256(tool.read_bytes()).hexdigest(),
            "review_evidence": "test review",
        }]}), encoding="utf-8")

    def test_approved_hashed_tool_passes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root)
            result = self.run_policy(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_changed_or_unapproved_tool_fails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_project(root, valid_hash=False)
            result = self.run_policy(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("hash differs", result.stdout)

    def test_generator_without_electrical_freeze_guard_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_generator(root, guarded=False)
            result = self.run_policy(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lacks mandatory electrical-freeze guard", result.stdout)

    def test_generator_with_live_electrical_freeze_guard_passes_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_generator(root, guarded=True)
            result = self.run_policy(root)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_generator_calling_guard_after_write_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_generator(root, guarded=True)
            tool = root / "tools" / "pcb_design" / "generators" / "make_schematic.py"
            tool.write_text(
                "from check_electrical_freeze import require_generation_authorized\n\n"
                "def main(project):\n    open('design.kicad_sch', 'w')\n    require_generation_authorized(project)\n",
                encoding="utf-8",
            )
            manifest = root / "docs" / "tooling-manifest.json"
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["tools"][0]["sha256"] = hashlib.sha256(tool.read_bytes()).hexdigest()
            manifest.write_text(json.dumps(data), encoding="utf-8")
            result = self.run_policy(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("writes without a preceding electrical-freeze guard", result.stdout)

    def test_guard_in_an_unreachable_function_does_not_authorize_writer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.make_generator(root, guarded=True)
            tool = root / "tools" / "pcb_design" / "generators" / "make_schematic.py"
            tool.write_text(
                "from check_electrical_freeze import require_generation_authorized\n\n"
                "def unused(project):\n    require_generation_authorized(project)\n\n"
                "def main(project):\n    open('design.kicad_sch', 'w')\n",
                encoding="utf-8",
            )
            manifest = root / "docs" / "tooling-manifest.json"
            data = json.loads(manifest.read_text(encoding="utf-8"))
            data["tools"][0]["sha256"] = hashlib.sha256(tool.read_bytes()).hexdigest()
            manifest.write_text(json.dumps(data), encoding="utf-8")
            result = self.run_policy(root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("scope main writes without", result.stdout)
