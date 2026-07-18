# Dependency contract

- Status: pending

## Allowed sources

1. Files inside this repository.
2. The KiCad toolchain declared in `docs/kicad-toolchain.json`.
3. Dependencies recorded and promoted in the ledger below.
4. Component records exported into `docs/component-catalog/` and then recorded
   in the ledger below.

## Prohibited discovery

- Do not scan, search, or reuse files from adjacent repositories, home folders,
  drives, cloud folders, or prior projects without explicit user authorization.
- Do not infer KiCad syntax from arbitrary local files.
- Do not make an authoritative output depend on a private scratch file or a
  machine-specific path.
- Do not use the per-user component cache directly as authoritative evidence;
  export and review the exact record in this repository first.

## Dependency ledger

| ID | Type | Source and provenance | Version | License | SHA-256 | Promoted repository path | User approval |
| --- | --- | --- | --- | --- | --- | --- | --- |
| TOOL-IBOM | vendored review code | openscopeproject/InteractiveHtmlBom release v2.11.2, commit `de7fad7ead9b73cea7eb17afa02c6ce9ce17a6ab` | 2.11.2 | MIT | artifact `e21919c4ed174d72fdce40f89aef905c42f18bcfc81dd3ff6a66524d3f5be651` | `third_party/interactive_html_bom/` | approved by framework owner 2026-07-18 |
| TOOL-PCBDRAW | vendored review code | yaqwsx/PcbDraw release v1.2.0, commit `9f6bfe8bc0aa398a6b6e91993b19ce1271fe312f` | 1.2.0 renderer subset | MIT | artifact `70f855c5f3c9493669ead9155e2abc92f46774a1a2dc660fd27fadbbbf6e3e84` | `third_party/pcbdraw/` | approved by framework owner 2026-07-18 |
| RUNTIME-PILLOW | Python image runtime | Pillow release from PyPI | 12.3.0 | MIT-CMU | platform wheel recorded by pip installation receipt | isolated per-user virtual environment; no project code | approved by framework owner 2026-07-18 |

## Promotion procedure

Before using an external resource, stop and record why it is needed. Obtain
explicit user approval, then copy only the necessary asset or reusable code into
this repository, record its provenance/license/hash above, add a deterministic
test, and commit it before using it for authoritative hardware.
