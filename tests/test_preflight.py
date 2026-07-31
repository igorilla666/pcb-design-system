from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import preflight  # noqa: E402


class PreflightTests(unittest.TestCase):
    def git_project(self, root: Path) -> None:
        subprocess.run(["git", "init", "-b", "main"], cwd=root, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=root, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.invalid"], cwd=root, check=True)

    def test_git_probe_requires_writable_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.git_project(root)
            real_probe = preflight.writable_probe

            def deny_git(path: Path, prefix: str) -> None:
                if prefix == ".pcb-preflight-git-":
                    raise PermissionError("read-only test mount")
                real_probe(path, prefix)

            with patch("preflight.writable_probe", side_effect=deny_git):
                result = preflight.check_git(root)
            self.assertEqual(result.status, "FAIL")
            self.assertIn("not writable", result.detail)

    def test_network_is_skipped_unless_required(self) -> None:
        result = preflight.check_network([], 0.1, required=False)
        self.assertEqual([item.status for item in result], ["SKIP"])

    def test_required_network_failure_is_fail_closed(self) -> None:
        with patch("preflight.urllib.request.urlopen", side_effect=urllib.error.URLError("DNS blocked")):
            result = preflight.check_network(["https://manufacturer.invalid/data.pdf"], 0.1, required=True)
        self.assertEqual([item.status for item in result], ["FAIL"])
        self.assertIn("DNS blocked", result[0].detail)

    def test_kicad_is_skipped_unless_required(self) -> None:
        result = preflight.check_kicad(Path.cwd(), None, required=False)
        self.assertEqual(result.status, "SKIP")

    def test_missing_agent_launcher_fails(self) -> None:
        result = preflight.check_agent_launcher(Path("definitely-missing-codex-launcher"))
        self.assertEqual(result.status, "FAIL")
        self.assertIn("does not exist", result.detail)

    def test_cli_core_preflight_passes_on_initialized_project(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project = base / "project"
            cache = base / "catalog-cache"
            init = SCRIPTS / "init_project.py"
            initialized = subprocess.run(
                [
                    sys.executable,
                    str(init),
                    "Preflight fixture",
                    str(project),
                    "--git-name",
                    "Test User",
                    "--git-email",
                    "test@example.invalid",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(initialized.returncode, 0, initialized.stderr)
            result = subprocess.run(
                [
                    sys.executable,
                    str(project / "tools" / "pcb_design" / "preflight.py"),
                    str(project),
                    "--cache-dir",
                    str(cache),
                    "--json",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            payload = json.loads(result.stdout)
            self.assertEqual(payload["status"], "PASS")
            statuses = {item["name"]: item["status"] for item in payload["checks"]}
            self.assertEqual(statuses["git"], "PASS")
            self.assertEqual(statuses["catalog"], "PASS")
            self.assertEqual(statuses["network"], "SKIP")
            self.assertEqual(statuses["kicad"], "SKIP")
            self.assertEqual(statuses["agent-launcher"], "SKIP")


if __name__ == "__main__":
    unittest.main()
