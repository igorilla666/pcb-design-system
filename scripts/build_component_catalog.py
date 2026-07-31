#!/usr/bin/env python3
"""Build a deterministic, publishable component catalog from normalized feeds."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from component_catalog import SCHEMA_VERSION, CatalogError, canonical_catalog_bytes, utc_now, validate_record


def read_source(value: str, timeout: float) -> bytes:
    if value.startswith(("https://", "http://", "file://")):
        request = urllib.request.Request(value, headers={"User-Agent": "pcb-design-system-catalog-builder/1"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    return Path(value).expanduser().read_bytes()


def parse_records(raw: bytes, label: str) -> list[dict[str, Any]]:
    text = raw.decode("utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, dict):
        value = value.get("components")
    if not isinstance(value, list):
        raise CatalogError(f"normalized feed must contain a component list: {label}")
    return [validate_record(item) for item in value]


def load_ranking(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    candidates = value.get("candidates") if isinstance(value, dict) else None
    if not isinstance(candidates, list):
        raise CatalogError("popularity ranking must contain a candidates list")
    output: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("mpn"), str):
            output[candidate["mpn"].casefold()] = candidate
    return output


def load_manufacturer_registry(path: Path | None) -> dict[str, set[str]]:
    if path is None:
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    manufacturers = value.get("manufacturers") if isinstance(value, dict) else None
    if not isinstance(manufacturers, list):
        raise CatalogError("manufacturer registry must contain a manufacturers list")
    output: dict[str, set[str]] = {}
    for entry in manufacturers:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise CatalogError("invalid manufacturer registry entry")
        domains = entry.get("official_datasheet_domains")
        if not isinstance(domains, list) or not domains:
            raise CatalogError(f"manufacturer has no official datasheet domains: {entry['name']}")
        output[entry["name"].casefold()] = {str(domain).casefold().strip(".") for domain in domains}
    return output


def verify_official_sources(
    record: dict[str, Any], registry: dict[str, set[str]], *, download: bool = False, timeout: float = 30.0
) -> None:
    domains = registry.get(record["manufacturer"].casefold())
    if not domains:
        raise CatalogError(f"manufacturer is absent from official-domain registry: {record['manufacturer']}")
    sources = {source.get("id"): source for source in record.get("sources", []) if isinstance(source, dict)}
    for source in sources.values():
        url = source.get("url")
        digest = source.get("sha256")
        if not isinstance(url, str) or urlparse(url).scheme != "https":
            raise CatalogError(f"component source is not HTTPS: {record['id']}")
        hostname = (urlparse(url).hostname or "").casefold()
        if not any(hostname == domain or hostname.endswith("." + domain) for domain in domains):
            raise CatalogError(f"component source is not on an approved manufacturer domain: {record['id']}")
        if not isinstance(digest, str) or len(digest) != 64 or any(char not in "0123456789abcdefABCDEF" for char in digest):
            raise CatalogError(f"component source has invalid SHA-256: {record['id']}")
        if download:
            request = urllib.request.Request(url, headers={"User-Agent": "pcb-design-system-source-verifier/1"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                final_hostname = (urlparse(response.geturl()).hostname or "").casefold()
                if not any(final_hostname == domain or final_hostname.endswith("." + domain) for domain in domains):
                    raise CatalogError(f"manufacturer source redirected outside approved domains: {record['id']}")
                raw = response.read(50 * 1024 * 1024 + 1)
            if len(raw) > 50 * 1024 * 1024:
                raise CatalogError(f"manufacturer datasheet exceeds 50 MiB: {record['id']}")
            if not raw.startswith(b"%PDF-"):
                raise CatalogError(f"manufacturer source is not a PDF datasheet: {record['id']}")
            if hashlib.sha256(raw).hexdigest().casefold() != digest.casefold():
                raise CatalogError(f"manufacturer datasheet SHA-256 mismatch: {record['id']}")
    for measurement in record.get("technical", {}).values():
        reference = str(measurement.get("source_ref", "")).split(":p", 1)[0].split(":table", 1)[0]
        if reference not in sources:
            raise CatalogError(f"technical measurement references an unknown source: {record['id']} {reference}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", required=True, help="Normalized JSON/JSONL path or URL; repeatable")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--base-url", required=True, help="Public directory or release-download URL")
    parser.add_argument("--source-name", default="authorized normalized component feed")
    parser.add_argument("--ranking", type=Path, help="Aggregate open-hardware popularity report")
    parser.add_argument("--minimum-projects", type=int, default=1)
    parser.add_argument("--minimum-owners", type=int, default=1)
    parser.add_argument("--require-verified", action="store_true")
    parser.add_argument("--manufacturer-registry", type=Path)
    parser.add_argument("--verify-source-downloads", action="store_true")
    parser.add_argument("--source-timeout", type=float, default=30.0)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    try:
        merged: dict[str, dict[str, Any]] = {}
        ranking = load_ranking(args.ranking)
        manufacturer_registry = load_manufacturer_registry(args.manufacturer_registry)
        source_hashes: list[dict[str, str]] = []
        for source in args.input:
            raw = read_source(source, args.timeout)
            source_hashes.append({"source": source, "sha256": hashlib.sha256(raw).hexdigest()})
            for record in parse_records(raw, source):
                if args.require_verified and record.get("verification", {}).get("status") not in {
                    "datasheet-reviewed", "prototype-validated"
                }:
                    raise CatalogError(f"component is not datasheet-reviewed: {record['id']}")
                if args.require_verified:
                    verify_official_sources(
                        record, manufacturer_registry,
                        download=args.verify_source_downloads, timeout=args.source_timeout,
                    )
                if ranking:
                    popularity = ranking.get(record["mpn"].casefold())
                    if (
                        popularity is None
                        or int(popularity.get("project_count", 0)) < args.minimum_projects
                        or int(popularity.get("owner_count", 0)) < args.minimum_owners
                    ):
                        continue
                    record = dict(record)
                    record["popularity"] = {
                        "corpus": popularity.get("corpus"),
                        "project_count": popularity.get("project_count"),
                        "owner_count": popularity.get("owner_count"),
                        "score": popularity.get("score"),
                        "measured_at": popularity.get("measured_at"),
                    }
                key = record["id"].casefold()
                if key in merged and merged[key] != record:
                    raise CatalogError(f"conflicting duplicate component: {record['id']}")
                merged[key] = record
        components = sorted(merged.values(), key=lambda item: item["id"].casefold())
        content_digest = hashlib.sha256(
            (json.dumps(components, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
        ).hexdigest()
        version = "catalog-" + content_digest[:16]
        catalog = {
            "schema_version": SCHEMA_VERSION,
            "catalog_version": version,
            "generated_at": utc_now(),
            "source": {"name": args.source_name, "feeds": source_hashes},
            "components": components,
        }
        raw_catalog = canonical_catalog_bytes(catalog)
        compressed = gzip.compress(raw_catalog, compresslevel=9, mtime=0)
        artifact_name = "component-catalog.json.gz"
        manifest_name = "component-catalog-manifest.json"
        base_url = args.base_url.rstrip("/") + "/"
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "catalog_version": version,
            "generated_at": catalog["generated_at"],
            "component_count": len(components),
            "artifact": {
                "url": base_url + artifact_name,
                "bytes": len(compressed),
                "sha256": hashlib.sha256(compressed).hexdigest(),
                "content_sha256": hashlib.sha256(raw_catalog).hexdigest(),
            },
        }
        output = args.output_dir.expanduser().resolve()
        output.mkdir(parents=True, exist_ok=True)
        (output / artifact_name).write_bytes(compressed)
        (output / manifest_name).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"catalog_version": version, "component_count": len(components), "output_dir": str(output)}))
        return 0
    except (CatalogError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"Catalog build failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
