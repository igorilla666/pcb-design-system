from __future__ import annotations

import importlib.util
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "component_catalog.py"
BUILDER = ROOT / "scripts" / "build_component_catalog.py"
SPEC = importlib.util.spec_from_file_location("component_catalog", SCRIPT)
assert SPEC and SPEC.loader
CATALOG = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CATALOG)


def component(identifier: str, mpn: str) -> dict[str, object]:
    return {
        "id": identifier,
        "manufacturer": "Example Semiconductor",
        "mpn": mpn,
        "description": "Test transistor",
        "category": "transistor",
        "technical": {
            "collector_voltage": {
                "value": 40,
                "unit": "V",
                "conditions": "absolute maximum",
                "source_ref": "datasheet:test:p2",
            }
        },
        "sources": [{
            "id": "datasheet:test",
            "url": "https://manufacturer.example/test.pdf",
            "revision": "A",
            "sha256": "a" * 64,
        }],
        "verification": {"status": "datasheet-reviewed", "reviewed_at": "2026-07-18T00:00:00Z"},
    }


class ComponentCatalogTests(unittest.TestCase):
    def test_framework_root_supports_project_local_tool_layout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            tool = project / "tools" / "pcb_design" / "component_catalog.py"
            tool.parent.mkdir(parents=True)
            tool.write_text("# fixture\n", encoding="utf-8")
            bootstrap = project / "component-catalog" / "bootstrap-catalog.json"
            bootstrap.parent.mkdir()
            bootstrap.write_text("{}\n", encoding="utf-8")
            self.assertEqual(CATALOG.framework_root(tool), project)

    def build_feed(self, root: Path, records: list[dict[str, object]]) -> tuple[Path, dict[str, object]]:
        feed = root / "feed.json"
        output = root / "published"
        feed.write_text(json.dumps(records), encoding="utf-8")
        output.mkdir()
        result = subprocess.run(
            [sys.executable, str(BUILDER), "--input", str(feed), "--output-dir", str(output),
             "--base-url", output.as_uri()],
            check=False, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        manifest = json.loads((output / "component-catalog-manifest.json").read_text(encoding="utf-8"))
        return output, manifest

    def test_remote_update_builds_queryable_sqlite_cache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            output, manifest = self.build_feed(root, [component("example:test-40v", "TEST-40V")])
            message = CATALOG.update_catalog(cache, (output / "component-catalog-manifest.json").as_uri(), 2.0)
            self.assertIn(manifest["catalog_version"], message)
            self.assertEqual(CATALOG.query_records(cache, "TEST-40V", 5)[0]["id"], "example:test-40v")
            state = CATALOG.status(cache)
            self.assertEqual(state["public_components"], 1)
            self.assertEqual(state["personal_components"], 0)

    def test_bad_artifact_hash_preserves_last_valid_catalog(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            output, _ = self.build_feed(root, [component("example:test-40v", "TEST-40V")])
            manifest_path = output / "component-catalog-manifest.json"
            CATALOG.update_catalog(cache, manifest_path.as_uri(), 2.0)
            before = (cache / "public-catalog.json").read_bytes()
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["artifact"]["sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(CATALOG.CatalogError):
                CATALOG.update_catalog(cache, manifest_path.as_uri(), 2.0)
            self.assertEqual((cache / "public-catalog.json").read_bytes(), before)

    def test_personal_records_survive_public_install_and_export(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            project = root / "project"
            (project / "docs").mkdir(parents=True)
            record_path = root / "personal.json"
            record_path.write_text(json.dumps(component("personal:favorite", "FAVORITE")), encoding="utf-8")
            CATALOG.ensure_bootstrap(cache)
            CATALOG.add_personal(cache, record_path)
            CATALOG.install_catalog(cache, {
                "schema_version": 1, "catalog_version": "replacement",
                "generated_at": "2026-07-18T00:00:00Z", "components": [],
            }, {"source": "test"})
            self.assertEqual(CATALOG.status(cache)["personal_components"], 1)
            CATALOG.export_records(cache, project, ["personal:favorite"])
            exported = json.loads((project / "docs" / "component-catalog" / "records.json").read_text(encoding="utf-8"))
            self.assertEqual(exported["components"][0]["mpn"], "FAVORITE")

    def test_measurement_without_conditions_is_rejected(self) -> None:
        record = component("example:bad", "BAD")
        del record["technical"]["collector_voltage"]["conditions"]
        with self.assertRaises(CATALOG.CatalogError):
            CATALOG.validate_record(record)

    def test_project_ingest_recovers_records_and_hash_bound_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            project = root / "project"
            pdf = project / "docs" / "sources" / "official" / "part.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4\nreviewed fixture\n")
            record = component("example:recovered", "RECOVERED")
            record["sources"][0]["sha256"] = hashlib.sha256(pdf.read_bytes()).hexdigest()
            record["sources"][0]["project_path"] = "docs/sources/official/part.pdf"
            batch = project / "docs" / "component-catalog" / "recovered.json"
            batch.parent.mkdir(parents=True)
            batch.write_text(json.dumps({"schema_version": 1, "components": [record]}), encoding="utf-8")

            message = CATALOG.ingest_project(cache, project, batch)

            self.assertIn("1 salvati", message)
            self.assertEqual(CATALOG.status(cache)["personal_components"], 1)
            self.assertEqual(CATALOG.status(cache)["cached_source_documents"], 1)
            recovered = CATALOG.query_records(cache, "RECOVERED", 5)[0]
            self.assertNotIn("project_path", recovered["sources"][0])
            located = CATALOG.cached_sources(cache, "example:recovered")
            self.assertTrue(located["sources"][0]["available"])

    def test_project_ingest_hash_failure_leaves_catalog_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            project = root / "project"
            pdf = project / "docs" / "part.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4\nwrong hash\n")
            record = component("example:bad-recovery", "BAD-RECOVERY")
            record["sources"][0]["project_path"] = "docs/part.pdf"
            batch = project / "batch.json"
            batch.write_text(json.dumps({"schema_version": 1, "components": [record]}), encoding="utf-8")

            with self.assertRaises(CATALOG.CatalogError):
                CATALOG.ingest_project(cache, project, batch)

            self.assertEqual(CATALOG.status(cache)["personal_components"], 0)
            self.assertEqual(CATALOG.status(cache)["cached_source_documents"], 0)

    def test_project_ingest_does_not_silently_replace_different_record(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "cache"
            project = root / "project"
            pdf = project / "docs" / "part.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-1.4\nconflict fixture\n")
            record = component("example:conflict", "CONFLICT")
            record["sources"][0]["sha256"] = hashlib.sha256(pdf.read_bytes()).hexdigest()
            record["sources"][0]["project_path"] = "docs/part.pdf"
            batch = project / "batch.json"
            batch.write_text(json.dumps({"schema_version": 1, "components": [record]}), encoding="utf-8")
            CATALOG.ingest_project(cache, project, batch)
            record["description"] = "different reviewed interpretation"
            batch.write_text(json.dumps({"schema_version": 1, "components": [record]}), encoding="utf-8")

            with self.assertRaises(CATALOG.CatalogError):
                CATALOG.ingest_project(cache, project, batch)

    def test_publisher_accepts_reviewed_record_on_registered_manufacturer_domain(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            feed = root / "feed.json"
            registry = root / "manufacturers.json"
            output = root / "published"
            feed.write_text(json.dumps([component("example:test-40v", "TEST-40V")]), encoding="utf-8")
            registry.write_text(json.dumps({
                "manufacturers": [{
                    "name": "Example Semiconductor",
                    "official_datasheet_domains": ["manufacturer.example"],
                }]
            }), encoding="utf-8")
            result = subprocess.run([
                sys.executable, str(BUILDER), "--input", str(feed),
                "--output-dir", str(output), "--base-url", output.as_uri(),
                "--require-verified", "--manufacturer-registry", str(registry),
            ], check=False, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
