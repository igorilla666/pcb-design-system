# Electrical synthesis freeze

KiCad generation is forbidden until this command passes:

```bash
python tools/pcb_design/check_electrical_freeze.py .
```

The command validates the live project records. It never trusts a prior PASS
file: changing `docs/schematic-source.json` or `docs/electrical-freeze.json`
invalidates the independent audit hashes immediately.

## Records

`docs/schematic-source.json` v2 is the exact electrical contract. Every
electrical component declares value, library identity, footprint, controlled
sources, and every physical pin. Each pin records one symbol number, the same
datasheet pin and footprint pad, its function/direction, and exactly one net or
explicit no-connect. The net list must be exactly bijective with those pins.

`docs/electrical-freeze.json` records the reasoning that produced the contract:
requirements and reciprocal decisions, controlled sources, whole-network
calculations, power/current budgets, component stress, signal ownership,
operating states, safe states, accepted assumptions, and no open questions.
Inputs used for a PASS calculation must be guaranteed values with their source
conditions; measurements or typical values can remain prototype evidence but
cannot authorize generation.

`docs/electrical-freeze-audit.json` is written only by a separate human or agent
run working read-only. It binds to exact SHA-256 hashes of both records. The
auditor must try to falsify pin/footprint mapping, net continuity, complete power
network, stress, every operating/safe state, guaranteed source limits, and
whether a generator would still need to guess. Any blocking finding means FAIL.

## Generator enforcement

Every promoted Python file under `tools/pcb_design/generators/` must contain:

```python
from check_electrical_freeze import require_generation_authorized

require_generation_authorized(project_root)  # before opening or writing KiCad files
```

`check_tool_policy.py` rejects a generator without that import and call. The
guard revalidates the records and independent audit immediately before writes.

## Regression basis

The structured checks preserve failures discovered in the PIC-programmer blind
run: missing rails and negative-source parts, component/stress inventory drift,
omitted transistor pins, single-node/floating nets, partial local calculations,
typical data used as guarantees, incomplete state tables, conflicting signal
ownership, blocking assumptions, and self-authored or stale audits.
