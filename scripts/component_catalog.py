#!/usr/bin/env python3
"""Maintain and query the per-user PCB component catalog.

The public catalog is replaceable and remotely updated. Personal records live in
a separate database and are never overwritten by a public update. A component
must be exported into a project before it may become an authoritative design
input.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "component-catalog" / "catalog-config.json"
BOOTSTRAP_PATH = ROOT / "component-catalog" / "bootstrap-catalog.json"
DEFAULT_MANIFEST_URL = (
    "https://github.com/igorilla666/pcb-design-system/releases/latest/download/"
    "component-catalog-manifest.json"
)


class CatalogError(RuntimeError):
    pass


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def cache_root(override: Path | None = None) -> Path:
    if override is not None:
        return override.expanduser().resolve()
    configured = os.environ.get("PCB_DESIGN_COMPONENT_CATALOG_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "pcb-design-system" / "component-catalog"


def load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise CatalogError(f"expected a JSON object: {path}")
    return value


def validate_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict):
        raise CatalogError("component record must be an object")
    required = ("id", "manufacturer", "mpn")
    for key in required:
        if not isinstance(record.get(key), str) or not record[key].strip():
            raise CatalogError(f"component record has invalid {key}")
    sources = record.get("sources", [])
    if not isinstance(sources, list):
        raise CatalogError(f"component {record['id']} sources must be a list")
    technical = record.get("technical", {})
    if not isinstance(technical, dict):
        raise CatalogError(f"component {record['id']} technical must be an object")
    for name, measurement in technical.items():
        if not isinstance(measurement, dict) or "value" not in measurement:
            raise CatalogError(f"component {record['id']} technical.{name} needs value")
        if not isinstance(measurement.get("source_ref"), str) or not measurement["source_ref"].strip():
            raise CatalogError(f"component {record['id']} technical.{name} needs source_ref")
        if "conditions" not in measurement:
            raise CatalogError(f"component {record['id']} technical.{name} needs conditions")
    if technical and not sources:
        raise CatalogError(f"component {record['id']} has technical data without provenance sources")
    vendor = record.get("vendor", {})
    if not isinstance(vendor, dict):
        raise CatalogError(f"component {record['id']} vendor must be an object")
    for vendor_name, overlay in vendor.items():
        if not isinstance(overlay, dict):
            raise CatalogError(f"component {record['id']} vendor.{vendor_name} must be an object")
        if not isinstance(overlay.get("observed_at"), str) or not overlay["observed_at"].strip():
            raise CatalogError(f"component {record['id']} vendor.{vendor_name} observed_at is required")
    return record


def validate_catalog(catalog: Any) -> dict[str, Any]:
    if not isinstance(catalog, dict):
        raise CatalogError("catalog must be a JSON object")
    if catalog.get("schema_version") != SCHEMA_VERSION:
        raise CatalogError(
            f"unsupported catalog schema {catalog.get('schema_version')!r}; expected {SCHEMA_VERSION}"
        )
    if not isinstance(catalog.get("catalog_version"), str) or not catalog["catalog_version"].strip():
        raise CatalogError("catalog_version is required")
    components = catalog.get("components")
    if not isinstance(components, list):
        raise CatalogError("components must be a list")
    seen: set[str] = set()
    for item in components:
        record = validate_record(item)
        key = record["id"].casefold()
        if key in seen:
            raise CatalogError(f"duplicate component id: {record['id']}")
        seen.add(key)
    return catalog


def write_database(path: Path, catalog: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            PRAGMA journal_mode=DELETE;
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE components (
                id TEXT PRIMARY KEY COLLATE NOCASE,
                manufacturer TEXT NOT NULL,
                mpn TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT NOT NULL,
                record_json TEXT NOT NULL
            );
            CREATE INDEX components_mpn ON components(mpn COLLATE NOCASE);
            CREATE INDEX components_manufacturer ON components(manufacturer COLLATE NOCASE);
            """
        )
        metadata = {
            "schema_version": str(catalog["schema_version"]),
            "catalog_version": catalog["catalog_version"],
            "generated_at": str(catalog.get("generated_at", "")),
            "content_sha256": sha256_bytes(canonical_catalog_bytes(catalog)),
        }
        connection.executemany("INSERT INTO metadata(key, value) VALUES (?, ?)", metadata.items())
        for record in catalog["components"]:
            connection.execute(
                "INSERT INTO components VALUES (?, ?, ?, ?, ?, ?)",
                (
                    record["id"],
                    record["manufacturer"],
                    record["mpn"],
                    str(record.get("description", "")),
                    str(record.get("category", "")),
                    json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                ),
            )
        connection.commit()
    finally:
        connection.close()


def ensure_personal_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS components (
                id TEXT PRIMARY KEY COLLATE NOCASE,
                manufacturer TEXT NOT NULL,
                mpn TEXT NOT NULL,
                record_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS personal_components_mpn
                ON components(mpn COLLATE NOCASE);
            """
        )
        connection.commit()
    finally:
        connection.close()


def canonical_catalog_bytes(catalog: dict[str, Any]) -> bytes:
    return (json.dumps(catalog, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")


def atomic_write(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def install_catalog(cache: Path, catalog: dict[str, Any], state: dict[str, Any]) -> None:
    validate_catalog(catalog)
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as temporary_dir:
        temporary = Path(temporary_dir)
        json_path = temporary / "public-catalog.json"
        database_path = temporary / "public.sqlite3"
        json_path.write_bytes(canonical_catalog_bytes(catalog))
        write_database(database_path, catalog)
        os.replace(json_path, cache / "public-catalog.json")
        os.replace(database_path, cache / "public.sqlite3")
    state = dict(state)
    state.update(
        {
            "schema_version": SCHEMA_VERSION,
            "catalog_version": catalog["catalog_version"],
            "content_sha256": sha256_bytes(canonical_catalog_bytes(catalog)),
            "installed_at": utc_now(),
        }
    )
    atomic_write(cache / "state.json", (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    ensure_personal_database(cache / "personal.sqlite3")


def ensure_bootstrap(cache: Path) -> None:
    if (cache / "public.sqlite3").is_file() and (cache / "state.json").is_file():
        ensure_personal_database(cache / "personal.sqlite3")
        return
    catalog = validate_catalog(load_json(BOOTSTRAP_PATH))
    install_catalog(cache, catalog, {"source": "bundled-bootstrap"})


def read_limited(response: Any, limit: int = MAX_DOWNLOAD_BYTES) -> bytes:
    content_length = response.headers.get("Content-Length")
    if content_length and int(content_length) > limit:
        raise CatalogError(f"download exceeds {limit} bytes")
    value = response.read(limit + 1)
    if len(value) > limit:
        raise CatalogError(f"download exceeds {limit} bytes")
    return value


def fetch(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json, application/gzip", "User-Agent": "pcb-design-system-catalog/1"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if urllib.parse.urlparse(url).scheme == "https" and urllib.parse.urlparse(response.geturl()).scheme != "https":
                raise CatalogError("HTTPS catalog download redirected to an insecure URL")
            return read_limited(response)
    except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
        raise CatalogError(f"download failed for {url}: {exc}") from exc


def decompress_limited(value: bytes, limit: int = MAX_DOWNLOAD_BYTES) -> bytes:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(value), mode="rb") as stream:
            result = stream.read(limit + 1)
    except OSError as exc:
        raise CatalogError(f"invalid gzip catalog artifact: {exc}") from exc
    if len(result) > limit:
        raise CatalogError(f"decompressed catalog exceeds {limit} bytes")
    return result


def configured_manifest_url(explicit: str | None) -> str:
    if explicit:
        return explicit
    environment = os.environ.get("PCB_DESIGN_COMPONENT_CATALOG_MANIFEST_URL")
    if environment:
        return environment
    if CONFIG_PATH.is_file():
        configured = load_json(CONFIG_PATH).get("manifest_url")
        if isinstance(configured, str) and configured.strip():
            return configured.strip()
    return DEFAULT_MANIFEST_URL


def update_catalog(cache: Path, manifest_url: str, timeout: float) -> str:
    ensure_bootstrap(cache)
    current = load_json(cache / "state.json")
    manifest_bytes = fetch(manifest_url, timeout)
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"invalid remote manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        raise CatalogError("remote manifest has an unsupported schema")
    artifact = manifest.get("artifact")
    if not isinstance(artifact, dict):
        raise CatalogError("remote manifest is missing artifact")
    expected_hash = artifact.get("sha256")
    artifact_url = artifact.get("url")
    if not isinstance(expected_hash, str) or len(expected_hash) != 64:
        raise CatalogError("remote manifest has an invalid artifact hash")
    if not isinstance(artifact_url, str) or not artifact_url:
        raise CatalogError("remote manifest has no artifact URL")
    if current.get("artifact_sha256") == expected_hash:
        return f"catalogo aggiornato: {current.get('catalog_version', 'sconosciuto')}"
    resolved_url = urllib.parse.urljoin(manifest_url, artifact_url)
    compressed = fetch(resolved_url, timeout)
    if sha256_bytes(compressed) != expected_hash:
        raise CatalogError("catalog artifact SHA-256 mismatch")
    try:
        raw = decompress_limited(compressed)
        catalog = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"invalid catalog artifact: {exc}") from exc
    validate_catalog(catalog)
    if catalog["catalog_version"] != manifest.get("catalog_version"):
        raise CatalogError("manifest and catalog versions do not match")
    expected_content = artifact.get("content_sha256")
    if expected_content and sha256_bytes(canonical_catalog_bytes(catalog)) != expected_content:
        raise CatalogError("catalog content SHA-256 mismatch")
    install_catalog(
        cache,
        catalog,
        {
            "source": manifest_url,
            "manifest_checked_at": utc_now(),
            "artifact_sha256": expected_hash,
        },
    )
    return f"catalogo installato: {catalog['catalog_version']} ({len(catalog['components'])} componenti)"


def query_records(cache: Path, term: str, limit: int) -> list[dict[str, Any]]:
    ensure_bootstrap(cache)
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    pattern = f"%{term}%"
    sources = (
        (cache / "personal.sqlite3", "SELECT record_json FROM components WHERE id LIKE ? OR mpn LIKE ? OR manufacturer LIKE ? LIMIT ?"),
        (cache / "public.sqlite3", "SELECT record_json FROM components WHERE id LIKE ? OR mpn LIKE ? OR manufacturer LIKE ? OR description LIKE ? LIMIT ?"),
    )
    for path, statement in sources:
        connection = sqlite3.connect(path)
        try:
            parameters: tuple[Any, ...]
            if path.name == "personal.sqlite3":
                parameters = (pattern, pattern, pattern, limit)
            else:
                parameters = (pattern, pattern, pattern, pattern, limit)
            for (record_json,) in connection.execute(statement, parameters):
                record = json.loads(record_json)
                key = record["id"].casefold()
                if key not in seen:
                    output.append(record)
                    seen.add(key)
                if len(output) >= limit:
                    return output
        finally:
            connection.close()
    return output


def add_personal(cache: Path, source: Path) -> str:
    ensure_bootstrap(cache)
    record = validate_record(load_json(source))
    if not record.get("sources"):
        raise CatalogError("personal component needs at least one provenance source")
    connection = sqlite3.connect(cache / "personal.sqlite3")
    try:
        connection.execute(
            "INSERT OR REPLACE INTO components(id, manufacturer, mpn, record_json, updated_at) VALUES (?, ?, ?, ?, ?)",
            (
                record["id"], record["manufacturer"], record["mpn"],
                json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True), utc_now(),
            ),
        )
        connection.commit()
    finally:
        connection.close()
    return f"componente personale salvato: {record['id']}"


def export_records(cache: Path, project: Path, identifiers: list[str]) -> str:
    if not identifiers:
        raise CatalogError("at least one --id is required")
    records: list[dict[str, Any]] = []
    for identifier in identifiers:
        matches = query_records(cache, identifier, 20)
        exact = next((item for item in matches if item["id"].casefold() == identifier.casefold()), None)
        if exact is None:
            raise CatalogError(f"component not found: {identifier}")
        records.append(exact)
    state = load_json(cache / "state.json")
    payload = {
        "schema_version": SCHEMA_VERSION,
        "public_catalog_version": state.get("catalog_version"),
        "public_catalog_sha256": state.get("content_sha256"),
        "exported_at": utc_now(),
        "components": sorted(records, key=lambda item: item["id"].casefold()),
    }
    destination = project.expanduser().resolve() / "docs" / "component-catalog" / "records.json"
    atomic_write(destination, (json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))
    return f"esportati {len(records)} componenti in {destination}"


def status(cache: Path) -> dict[str, Any]:
    ensure_bootstrap(cache)
    state = load_json(cache / "state.json")
    public_connection = sqlite3.connect(cache / "public.sqlite3")
    personal_connection = sqlite3.connect(cache / "personal.sqlite3")
    try:
        public_count = public_connection.execute("SELECT COUNT(*) FROM components").fetchone()[0]
        personal_count = personal_connection.execute("SELECT COUNT(*) FROM components").fetchone()[0]
    finally:
        public_connection.close()
        personal_connection.close()
    state.update({"cache_dir": str(cache), "public_components": public_count, "personal_components": personal_count})
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    update = commands.add_parser("update", help="Check and atomically install the newest public catalog")
    update.add_argument("--manifest-url")
    update.add_argument("--timeout", type=float, default=5.0)
    commands.add_parser("status", help="Show installed public and personal catalog state")
    query = commands.add_parser("query", help="Return compact matching component records")
    query.add_argument("term")
    query.add_argument("--limit", type=int, default=10)
    add = commands.add_parser("add", help="Add or replace one verified personal component JSON record")
    add.add_argument("record", type=Path)
    export = commands.add_parser("export", help="Promote selected records into a PCB project")
    export.add_argument("--project", type=Path, required=True)
    export.add_argument("--id", action="append", default=[])
    args = parser.parse_args()
    cache = cache_root(args.cache_dir)
    try:
        if args.command == "update":
            if os.environ.get("PCB_DESIGN_COMPONENT_CATALOG_UPDATE_DISABLED", "").casefold() in {"1", "true", "yes"}:
                ensure_bootstrap(cache)
                print("aggiornamento catalogo disabilitato; uso cache locale")
            else:
                try:
                    print(update_catalog(cache, configured_manifest_url(args.manifest_url), args.timeout))
                except CatalogError as exc:
                    ensure_bootstrap(cache)
                    print(f"catalogo offline: uso ultima copia valida ({exc})")
            return 0
        if args.command == "status":
            print(json.dumps(status(cache), indent=2, ensure_ascii=False, sort_keys=True))
            return 0
        if args.command == "query":
            print(json.dumps(query_records(cache, args.term, max(1, args.limit)), indent=2, ensure_ascii=False, sort_keys=True))
            return 0
        if args.command == "add":
            print(add_personal(cache, args.record))
            return 0
        if args.command == "export":
            print(export_records(cache, args.project, args.id))
            return 0
    except (CatalogError, OSError, sqlite3.Error) as exc:
        print(f"Component catalog failed: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
