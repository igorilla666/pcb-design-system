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
