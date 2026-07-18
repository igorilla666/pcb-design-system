# Component catalog

The framework derives popularity from aggregate use in licensed open-hardware
projects and derives electrical facts only from official manufacturer documents.

## Storage layers

- `public.sqlite3` is an atomically replaceable per-user cache of a published
  catalog.
- `personal.sqlite3` contains user-added verified records and is never replaced
  by public updates.
- `source-documents/<sha256-prefix>/<sha256>.pdf` retains one verified local
  copy of each reviewed official PDF. The path is content-addressed and is not
  stored as an authoritative project dependency.
- `docs/component-catalog/records.json` is the project-owned snapshot. Only
  records promoted there may influence authoritative schematic generation.

Windows stores the databases below
`%LOCALAPPDATA%/pcb-design-system/component-catalog`; Linux follows
`$XDG_DATA_HOME` or `~/.local/share/pcb-design-system/component-catalog`.

The launcher checks the small remote manifest on every start. A catalog is
downloaded only when its SHA-256 changes. Downloads are size-limited, validated,
and installed atomically. Network and server failures fall back to the last
valid catalog; the bundled empty bootstrap makes first offline startup safe.

Use:

```bash
python scripts/component_catalog.py update
python scripts/component_catalog.py status
python scripts/component_catalog.py query 2N3904
python scripts/component_catalog.py add verified-component.json
python scripts/component_catalog.py ingest-project --project . --records docs/component-catalog/recovered.json
python scripts/component_catalog.py sources --id onsemi:2n3904
python scripts/component_catalog.py export --project . --id onsemi:2n3904
```

## Required write-back after datasheet review

Datasheet review is not complete until its reusable result is written to
`docs/component-catalog/recovered.json` (or an equivalent schema-1 batch) and
`ingest-project` succeeds. Each source includes its project-relative
`project_path` and expected SHA-256. The importer validates every record and PDF
before changing the personal database, removes machine/project paths from the
stored record, and refuses to replace a differing record unless `--replace` is
explicitly reviewed.

The compact record must preserve the exact MPN, package/pin contract, technical
values with conditions and page/table references, verification method, and any
accepted/rejected/project-specific suitability conclusion. A future run queries
the record first. It uses `sources --id ...` only when a targeted check against
the cached PDF is necessary; it must not extract the entire PDF again merely to
rediscover saved facts.

Project `records.json` remains the authoritative snapshot. The personal catalog
and cached PDF are discovery/reuse aids and must be exported and recorded in
`docs/DEPENDENCIES.md` before they affect hardware.

`PCB_DESIGN_COMPONENT_CATALOG_MANIFEST_URL` selects a test or private manifest.
`PCB_DESIGN_COMPONENT_CATALOG_UPDATE_DISABLED=1` disables network updates while
retaining local use. `PCB_DESIGN_COMPONENT_CATALOG_DIR` selects an isolated
cache, primarily for tests.

## Published feed contract

The weekly collector reads Kitspace's public `boards.txt` index, temporarily
clones the listed projects, requires a root license file, and parses only
explicit MPN columns in supported CSV/TSV BOM files. Each MPN counts at most once
per project. Ranking gives priority to distinct repository-owner count and then
to project count, reducing the effect of repeated parts inside one design or one
publisher's family of boards. Repository URL, revision, BOM hash and license-file
hash are retained as reproducible evidence; project files are not redistributed.

The ranking is only a candidate queue. A component enters the downloadable
catalog only when a record in `component-catalog/verified-components.json`:

- identifies manufacturer and exact MPN;
- has `verification.status` equal to `datasheet-reviewed` or
  `prototype-validated`;
- cites an HTTPS datasheet on a domain registered for that manufacturer in
  `component-catalog/manufacturers.json`;
- records the datasheet SHA-256;
- still downloads as a PDF from that approved domain and matches the recorded
  SHA-256 at publication time;
- binds every technical value to conditions and a source reference;
- appears in at least two projects from two distinct repository owners.

The official KiCad libraries may be used as a separate symbol/footprint
availability signal, with their CC-BY-SA attribution preserved, but their mere
presence does not prove component popularity or electrical correctness.
