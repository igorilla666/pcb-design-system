from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_electrical_freeze import valid_records, write_json
except ModuleNotFoundError:  # unittest discovery imports modules directly from tests/
    from test_electrical_freeze import valid_records, write_json


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


class AuditWorkflowTests(unittest.TestCase):
    def test_independent_runner_records_process_and_seals_pass(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            valid_records(root)
            auditor = root / "fixture-auditor.py"
            auditor.write_text(
                "import json, os\n"
                "packet=json.load(open(os.environ['PCB_AUDIT_PACKET'], encoding='utf-8'))\n"
                "scope=packet['request']['required_scope']\n"
                "evidence=[{'id':f'E-{i}', 'kind':'inspection', "
                "'statement':f'Independent process verified {name} against all frozen records.', "
                "'reviewed_refs':[name,'REQ-1','A-PWR']} for i,name in enumerate(scope,1)]\n"
                "result={'status':'passed','verdict':'pass','evidence':evidence,"
                "'scope_checks':[{'id':name,'status':'pass','method':f'Attempted to falsify {name} in isolated context.',"
                "'evidence_refs':[f'E-{i}']} for i,name in enumerate(scope,1)],'blocking_findings':[]}\n"
                "json.dump(result,open(os.environ['PCB_AUDIT_OUTPUT'],'w',encoding='utf-8'))\n",
                encoding="utf-8",
            )
            completed = subprocess.run(
                [
                    sys.executable, str(SCRIPTS / "run_independent_audit.py"),
                    "--auditor-id", "external-auditor", "--audit-run-id", "audit-process-1",
                    "--context-id", "context-process-1", str(root), "--", sys.executable, str(auditor),
                ],
                check=False, capture_output=True, text=True,
            )
            live = json.loads((root / "docs" / "electrical-freeze-audit.json").read_text())
            transcript_exists = (root / live["transcript_path"]).is_file()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertEqual(live["independence"]["execution_mode"], "separate-process")
        self.assertTrue(transcript_exists)

    def test_prepare_then_seal_a_separate_audit(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _source, _freeze, audit = valid_records(root)
            request = root / "docs" / "electrical-freeze-audit-request.json"
            request.unlink()
            (root / "docs" / "electrical-freeze-audit.json").unlink()
            prepared = subprocess.run(
                [sys.executable, str(SCRIPTS / "prepare_electrical_audit.py"), str(root), "--request-id", "request-test"],
                check=False, capture_output=True, text=True,
            )
            draft = root / "docs" / "audits" / "audit-draft.json"
            for field in (
                "format", "request_id", "audit_request_sha256", "design_brief_sha256",
                "schematic_source_sha256", "freeze_sha256", "audited_at", "transcript_path",
                "transcript_sha256", "reviewed_files",
            ):
                audit.pop(field, None)
            write_json(draft, audit)
            sealed = subprocess.run(
                [
                    sys.executable, str(SCRIPTS / "seal_electrical_audit.py"), str(root),
                    str(draft), str(root / "docs" / "audits" / "audit-002.md"),
                ],
                check=False, capture_output=True, text=True,
            )
            live = json.loads((root / "docs" / "electrical-freeze-audit.json").read_text())
        self.assertEqual(prepared.returncode, 0, prepared.stdout + prepared.stderr)
        self.assertEqual(sealed.returncode, 0, sealed.stdout + sealed.stderr)
        self.assertEqual(live["request_id"], "request-test")
        self.assertIn("transcript_sha256", live)

    def test_prepare_refuses_an_incomplete_synthesis(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _source, freeze, _audit = valid_records(root)
            freeze["open_questions"] = [{"id": "Q1", "question": "Unknown stability"}]
            write_json(root / "docs" / "electrical-freeze.json", freeze)
            prepared = subprocess.run(
                [sys.executable, str(SCRIPTS / "prepare_electrical_audit.py"), str(root)],
                check=False, capture_output=True, text=True,
            )
        self.assertNotEqual(prepared.returncode, 0)
        self.assertIn("not ready", prepared.stdout)


if __name__ == "__main__":
    unittest.main()
