#!/usr/bin/env python3
"""Rank manufacturer part numbers found across an open-hardware BOM corpus."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


DEFAULT_INDEX = "https://raw.githubusercontent.com/kitspace/kitspace-v2/master/boards.txt"
MAX_BOM_BYTES = 5 * 1024 * 1024
MPN_HEADERS = {
    "mpn", "mpns", "partnumber", "partnumbers", "part", "parts",
    "mfrpart", "mfrparts", "mfrpartnumber", "mfrpartnumbers",
    "mfpart", "mfparts", "mfpartnumber", "mfpartnumbers",
    "manufpart", "manufparts", "manufpartnumber", "manufpartnumbers",
    "manufacturerpart", "manufacturerparts", "manufacturerpartnumber",
    "manufacturerpartnumbers",
}
MANUFACTURER_HEADERS = {"manufacturer", "manufacturers", "manufacturername", "mfr", "manuf"}
INVALID_MPNS = {"", "-", "?", "unknown", "none", "n/a", "na", "dnp", "generic", "tbd"}


class PopularityError(RuntimeError):
    pass


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalized_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def valid_mpn(value: str) -> bool:
    candidate = value.strip()
    if candidate.casefold() in INVALID_MPNS or len(candidate) > 100:
        return False
    if any(character in candidate for character in "\r\n\t"):
        return False
    return any(character.isalpha() for character in candidate) and any(
        character.isdigit() for character in candidate
    )


def parse_bom(path: Path) -> list[tuple[str, str]]:
    if path.stat().st_size > MAX_BOM_BYTES:
        raise PopularityError(f"BOM exceeds {MAX_BOM_BYTES} bytes: {path}")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,;")
    except csv.Error:
        dialect = csv.excel_tab if path.suffix.casefold() == ".tsv" else csv.excel
    rows = csv.reader(text.splitlines(), dialect)
    try:
        headers = next(rows)
    except StopIteration:
        return []
    normalized = [normalized_header(item) for item in headers]
    mpn_indexes = [index for index, item in enumerate(normalized) if item in MPN_HEADERS]
    manufacturer_index = next((index for index, item in enumerate(normalized) if item in MANUFACTURER_HEADERS), None)
    if not mpn_indexes:
        return []
    output: list[tuple[str, str]] = []
    for row in rows:
        manufacturer = ""
        if manufacturer_index is not None and manufacturer_index < len(row):
            manufacturer = row[manufacturer_index].strip()
        for index in mpn_indexes:
            if index >= len(row):
                continue
            for candidate in re.split(r"\s*[;|]\s*", row[index]):
                if valid_mpn(candidate):
                    output.append((candidate.strip(), manufacturer))
    return output


def configured_bom_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for configuration in root.rglob("kitspace.yaml"):
        if configuration.stat().st_size > 1024 * 1024:
            continue
        for line in configuration.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"^\s*bom\s*:\s*['\"]?([^'\"#]+)", line)
            if match:
                candidate = (configuration.parent / match.group(1).strip()).resolve()
                try:
                    candidate.relative_to(root.resolve())
                except ValueError:
                    continue
                if candidate.is_file():
                    paths.append(candidate)
    for name in ("1-click-bom.tsv", "1-click-bom.csv"):
        paths.extend(root.rglob(name))
    if not paths:
        paths.extend(list(root.rglob("*BOM*.tsv"))[:20])
        paths.extend(list(root.rglob("*bom*.tsv"))[:20])
        paths.extend(list(root.rglob("*BOM*.csv"))[:20])
        paths.extend(list(root.rglob("*bom*.csv"))[:20])
    return sorted({path.resolve() for path in paths if path.is_file()})


def repository_owner(url: str) -> str:
    parts = [part for part in re.split(r"[/:]", url.rstrip("/")) if part]
    return parts[-2].casefold() if len(parts) >= 2 else "unknown"


def clone_repository(url: str, destination: Path, timeout: float) -> str:
    result = subprocess.run(
        ["git", "clone", "--quiet", "--depth", "1", "--filter=blob:none", "--no-tags", url, str(destination)],
        check=False, capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode != 0:
        raise PopularityError(result.stderr.strip() or "git clone failed")
    revision = subprocess.run(
        ["git", "-C", str(destination), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    )
    return revision.stdout.strip()


def license_evidence(root: Path) -> list[dict[str, str]]:
    output = []
    for pattern in ("LICENSE*", "LICENCE*", "COPYING*"):
        for path in root.glob(pattern):
            if path.is_file() and path.stat().st_size <= 1024 * 1024:
                output.append({"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return sorted(output, key=lambda item: item["path"].casefold())


def analyze_repository(url: str, root: Path, revision: str, require_license: bool) -> dict[str, Any]:
    licenses = license_evidence(root)
    if require_license and not licenses:
        raise PopularityError("no root license file")
    observations: dict[str, dict[str, Any]] = {}
    bom_evidence = []
    for bom in configured_bom_paths(root):
        entries = parse_bom(bom)
        if not entries:
            continue
        bom_evidence.append({
            "path": bom.relative_to(root).as_posix(),
            "sha256": hashlib.sha256(bom.read_bytes()).hexdigest(),
        })
        for mpn, manufacturer in entries:
            key = mpn.casefold()
            current = observations.setdefault(key, {"mpn": mpn, "manufacturers": set()})
            if manufacturer:
                current["manufacturers"].add(manufacturer)
    if not observations:
        raise PopularityError("no unambiguous MPN fields in supported BOM files")
    return {
        "url": url,
        "owner": repository_owner(url),
        "revision": revision,
        "licenses": licenses,
        "boms": bom_evidence,
        "components": [
            {"mpn": item["mpn"], "manufacturers": sorted(item["manufacturers"], key=str.casefold)}
            for item in observations.values()
        ],
    }


def aggregate(projects: list[dict[str, Any]], corpus: str, measured_at: str) -> list[dict[str, Any]]:
    evidence: dict[str, list[dict[str, str]]] = defaultdict(list)
    owners: dict[str, set[str]] = defaultdict(set)
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    manufacturers: dict[str, Counter[str]] = defaultdict(Counter)
    for project in projects:
        for component in project["components"]:
            key = component["mpn"].casefold()
            spellings[key][component["mpn"]] += 1
            owners[key].add(project["owner"])
            for manufacturer in component["manufacturers"]:
                manufacturers[key][manufacturer] += 1
            evidence[key].append({"repository": project["url"], "revision": project["revision"]})
    output = []
    for key, rows in evidence.items():
        project_count = len(rows)
        owner_count = len(owners[key])
        output.append({
            "mpn": spellings[key].most_common(1)[0][0],
            "manufacturer_candidates": [
                {"name": name, "project_count": count} for name, count in manufacturers[key].most_common()
            ],
            "project_count": project_count,
            "owner_count": owner_count,
            "score": owner_count * 1000 + project_count,
            "corpus": corpus,
            "measured_at": measured_at,
            "evidence": rows,
        })
    return sorted(output, key=lambda item: (-item["score"], item["mpn"].casefold()))


def read_index(value: str, timeout: float) -> tuple[list[str], str]:
    if value.startswith(("https://", "http://")):
        request = urllib.request.Request(value, headers={"User-Agent": "pcb-design-system-popularity/1"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(2 * 1024 * 1024)
    else:
        raw = Path(value).read_bytes()
    return raw.decode("utf-8").split(), hashlib.sha256(raw).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-projects", type=int, default=250)
    parser.add_argument("--clone-timeout", type=float, default=60.0)
    parser.add_argument("--allow-missing-license", action="store_true")
    args = parser.parse_args()
    measured_at = utc_now()
    try:
        urls, index_hash = read_index(args.index, args.clone_timeout)
        projects = []
        skipped = []
        with tempfile.TemporaryDirectory(prefix="pcb-component-corpus-") as temporary:
            workspace = Path(temporary)
            for number, url in enumerate(urls[: max(0, args.max_projects)]):
                destination = workspace / f"project-{number:04d}"
                try:
                    revision = clone_repository(url, destination, args.clone_timeout)
                    projects.append(analyze_repository(url, destination, revision, not args.allow_missing_license))
                except (OSError, subprocess.SubprocessError, PopularityError) as exc:
                    skipped.append({"repository": url, "reason": str(exc)})
        payload = {
            "schema_version": 1,
            "corpus": "Kitspace boards.txt open-hardware BOM corpus",
            "index": {"url": args.index, "sha256": index_hash},
            "measured_at": measured_at,
            "projects_analyzed": len(projects),
            "projects_skipped": skipped,
            "project_evidence": projects,
            "candidates": aggregate(projects, "Kitspace boards.txt", measured_at),
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({
            "projects_analyzed": len(projects), "projects_skipped": len(skipped),
            "candidates": len(payload["candidates"]), "output": str(args.output.resolve()),
        }))
        return 0
    except (OSError, UnicodeDecodeError, urllib.error.URLError) as exc:
        print(f"Popularity collection failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
