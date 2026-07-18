# Project component records

The per-user catalog is a discovery cache, not an authoritative project input.
Before using a catalog component in schematic generation, export it here:

```bash
python tools/pcb_design/component_catalog.py export --project . --id manufacturer:mpn
```

Review the exported source, revision, hash, ratings, measurement conditions,
symbol pins and footprint pads. Then record the promoted dependency in
`docs/DEPENDENCIES.md`. Git preserves the exact record used by this project even
when the public or personal catalog changes later.

After reviewing a new official PDF, preserve the reusable result in
`recovered.json` and ingest it before ending the work session:

```bash
python tools/pcb_design/component_catalog.py ingest-project \
  --project . --records docs/component-catalog/recovered.json
```

The batch must contain schema version 1 and a non-empty `components` list. Each
source records its SHA-256 and a project-relative `project_path`. The importer
verifies the PDF, stores it once by content hash, and removes the local path from
the personal record. Use `sources --id manufacturer:mpn` to locate a cached PDF
for a targeted page check; do not re-extract a whole known datasheet.
