# Electrical synthesis, independent audit, and generation

KiCad generation is a seven-stage fail-closed flow.

## 1. Freeze the human brief

Record the original request and every clarification in `docs/design-brief.json`.
The human approves requirements and scenarios, not a predesigned circuit. Every
requirement identifies whether it came from the original request or a specific
answer. Approval is forbidden while `open_questions` is not empty.

## 2. Produce the electrical synthesis records

`docs/schematic-source.json` v3 is the exact component, pin, footprint, net and
no-connect contract. `docs/electrical-freeze.json` v3 binds to the brief,
schematic source and manufacturer-guidance hashes. It must cover every approved
requirement and scenario exactly.

Before freezing, complete `docs/manufacturer-guidance.json`. For every component
it records the official datasheet-application, reference-design, application-
note and layout search; adopted recommendations; and verified deviations. A
documented no-result is valid, but a missing search is not. See
[`manufacturer-guidance.md`](manufacturer-guidance.md).
If no official reference design is found, run
`resolve_manufacturer_guidance.py` and obtain the user's explicit recorded choice
before circuit synthesis. Later freeze decisions cite that approval; missing,
late or implicit consent blocks generation.

Every datasheet or catalog record used for pinout or a guaranteed limit is first
promoted inside the repository. The freeze records its path, manufacturer,
revision and SHA-256. A changed or missing source blocks the gate.

Analyses use finite numeric ranges and machine-checked limits. A result declares
`min`, `nominal`, `max` and `unit`; limits use `<=`, `>=` or `between`. Each
analysis explicitly lists the nets, components, states and power domains it
covers. Text such as `status: pass` never overrides a failed inequality.

## 3. Prepare and run the independent audit

First create an immutable request:

```bash
python tools/pcb_design/prepare_electrical_audit.py .
```

The preferred agent-neutral runner executes an auditor command in a separate
temporary working directory. It exposes the read-only packet path through
`PCB_AUDIT_PACKET` and expects JSON at `PCB_AUDIT_OUTPUT`:

```bash
python tools/pcb_design/run_independent_audit.py \
  --auditor-id AUDITOR_ID \
  --audit-run-id AUDIT_RUN_ID \
  --context-id CONTEXT_ID \
  . -- AUDITOR_COMMAND
```

The runner records stdout/stderr as the audit transcript and seals its hash.
The auditor must return structured evidence and one falsification method for
every required scope. A manual or externally orchestrated audit can instead be
sealed with:

```bash
python tools/pcb_design/seal_electrical_audit.py . AUDIT_DRAFT.json AUDIT_TRANSCRIPT.txt
```

Identity, run and context must differ from synthesis. Changing the brief,
source, manufacturer guidance, freeze, request or transcript invalidates
authorization immediately.

## 4. Check authorization

```bash
python tools/pcb_design/check_electrical_freeze.py .
```

Only `GENERATION AUTHORIZED` permits a generator to run.

## 5. Generate transactionally

Every promoted generator still calls the live guard in the same function and
before its first possible write. Run it only through:

```bash
python tools/pcb_design/run_authorized_generator.py . -- \
  python tools/pcb_design/generators/GENERATE.py ARGS...
```

The runner checks authorization and tool policy, snapshots existing KiCad
files, invokes the generator, runs the KiCad schematic gate and verifies source
parity. Any failure restores the previous KiCad files and removes partial new
outputs.

## 6. Prove generated electrical parity

`check_schematic_source_parity.py` compares the exported KiCad XML netlist with
the frozen source. Component references, values, library IDs, footprints, net
names and every connected pin must match exactly. ERC alone is not parity.

## 7. Review presentation separately

After electrical parity, run the normal batch review for ERC, layout-plan
coverage and schematic readability. Visual quality cannot turn an electrical
FAIL into PASS, and electrical parity cannot approve an unreadable drawing.

## Regression basis

The tests preserve defects found in Run 003 and later false-PASS probes:
omitted human requirements, missing scenarios, stale datasheets, incomplete
pin/pad contracts, missing rails, partial power calculations, inverted ranges,
limits without thresholds, unrelated analysis coverage, self-audit, weak or
stale audit evidence, unreachable guards and generated netlist drift.
