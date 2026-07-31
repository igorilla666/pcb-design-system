# PCB project agent instructions

Use repository files and Git as the source of truth. Do not rely on chat history
for project state, decisions, risks, tests, or release status.

The launcher or external runner must complete `preflight.py` before starting an
agent. A FAIL prevents the agent process from being created. The agent must
never run or repeat preflight; if no external PASS exists, stop and return
control to the user without inspecting the project.

After the external preflight PASS, before changing hardware:

1. Read `docs/PROJECT_STATE.md` and the latest `docs/PROJECT_LOG.md` entries.
2. Read applicable ADRs in `docs/decisions/`.
3. Check `git status` and preserve unrelated changes.
4. Identify the authoritative schematic, PCB, revision, and production variant.
5. Close KiCad before editing `.kicad_*` files outside KiCad.
6. Set `docs/kicad-toolchain.json` to the exact KiCad major version used for
   this project. Do not generate or edit hardware until it is declared.
7. Read `docs/DEPENDENCIES.md` and `docs/tooling-manifest.json`. Use only their allowed sources and approved tools. Do not scan or
   reuse material outside the repository/toolchain boundary without explicit
   user approval and promotion into the repository.

## Dependency boundary

The project repository, declared KiCad toolchain, and dependency ledger are the
only allowed sources. Do not search adjacent repositories, drives, home folders,
cloud folders, or previous projects for examples, syntax, code, symbols, or
templates. If an external resource is required, stop and record source, reason,
version, license, hash, destination, and user approval in `DEPENDENCIES.md`.
Promote and test the minimum required resource before using it in authoritative
hardware. Never set component or footprint defaults from a discovered project.

The per-user component catalog may be searched for discovery. Before a result
affects a schematic, export its exact record to `docs/component-catalog/`, review
its provenance and measurement conditions, and add it to `docs/DEPENDENCIES.md`.
After reviewing a new official datasheet, write its compact condition-bound
record to `docs/component-catalog/recovered.json` and run
`python tools/pcb_design/component_catalog.py ingest-project --project . --records docs/component-catalog/recovered.json`.
The review is not complete until this succeeds. Retain rejected candidates too,
so a later run does not repeat the same full-PDF analysis.

Before selecting or inventing a circuit topology, inspect the manufacturer's
official typical/recommended application, reference designs, application notes
and layout guidance for every component. Record the complete search in
`docs/manufacturer-guidance.json`. Adopt applicable recommendations by default;
every deviation needs a reason, valid worst-case analysis references, verified
status and validation evidence. `check_electrical_freeze.py` blocks generation
when any component or recommendation is missing or unresolved.

When the official search finds no manufacturer reference design, stop and warn
the user. Run `python tools/pcb_design/resolve_manufacturer_guidance.py .` and
offer the user two explicit choices: provide a controlled reference-design
source, or authorize a custom LLM circuit with recorded constraints and approved
requirement IDs. Never select a default or infer approval. Record this before
circuit synthesis; later freeze decisions must cite the approval. Until the
choice is recorded, schematic generation is forbidden.

Apply schematic changes first. Verify symbol pin, datasheet function, and
footprint pad as one contract. Store any generator used for authoritative KiCad
files in this repository; do not rely on agent scratch files.

## Tool boundary

Run only scripts with `status: approved` in `docs/tooling-manifest.json` when
they can affect authoritative hardware. Never run historical, diagnostic, or
unregistered scripts as a shortcut. Retain potentially useful historical tools
under `tools/pcb_design/legacy/` with `status: quarantined`; first review and
test them in an isolated fixture, remove external discovery and version fallback,
then promote the reviewed script and its tests out of `legacy/`.

The KiCad major in `docs/kicad-toolchain.json` is exact. A KiCad 8 executable or
library is not an acceptable fallback for a project declared for KiCad 10 (or
any other major). Stop and tell the user that the declared major is unavailable.

Plan and review readability separately from electrical connectivity. Before a
readability pass, complete `docs/schematic-layout.json` with the sheet, grid,
block bounds, titles, and component assignments. It is the canonical input for
any generator. Keep `docs/schematic-layout.md` as the concise human review
record. Keep experiments in ignored
`scratch/`, but promote any generator that produces an authoritative schematic
to `tools/pcb_design/generators/` with its declared inputs.

For a generated schematic, record components, reviewed pin-to-net mappings and
symbol sources in `docs/schematic-source.json`; keep only sheet/block geometry
in `docs/schematic-layout.json`. For generated or assisted PCB placement, keep
`docs/pcb-layout.json` small and use `docs/pcb-constraints/index.json` to locate
modular mechanical, manufacturing, netclass, ground, zone, routing,
power/thermal and assembly/test constraints. Do not hide decisions in Python
literals or load all modules unnecessarily.

Before any generator creates or changes a KiCad file, approve the human brief,
freeze the complete electrical contract with hashed local sources, prepare the
audit request and run the audit in a separate context. Only
`check_electrical_freeze.py` reporting `GENERATION AUTHORIZED` permits work.
Invoke generators through `run_authorized_generator.py`; it rolls back failed
output and proves exact source/netlist parity. Every writing scope inside the
generator also calls `require_generation_authorized(project_root)` first.

Before placing a component, complete and accept every indexed constraint module,
then run `python tools/pcb_design/check_pcb_constraints.py . --require-placement-ready`.
Netclasses, stackup, ground continuity and required
clearance corridors are placement inputs. Plan continuous copper first; pour and
inspect provisional zones after placement, then refill final zones after routing.
Generated placement remains a draft until format, parity, DRC and visual review.

Create a minimal board and pass its format gate first. Then use KiCad's Update
PCB from Schematic operation. Only that imported board may be placed by an agent
or generator. Never load or recreate PCB footprints independently: references,
footprints and nets originate from the approved schematic, and a missing
schematic footprint assignment blocks placement.

Required gates:

- `check_project.py --strict` checks records only; never call it electrical proof.
- `check_dependency_policy.py` must pass before authoritative generation or a
  batch review; it records a reproducible dependency boundary.
- `check_tool_policy.py` must pass before authoritative generation or a batch
  review; it proves every available project script is reviewed and registered.
- `check_electrical_freeze.py` must pass, including its independent audit, before
  any KiCad generation. It checks brief traceability, exact pin/net bijection,
  numeric power/current/stress limits, scenario coverage, hashed sources,
  manufacturer implementation guidance, separate audit evidence and live record
  hashes. It rejects incomplete official searches and unverified deviations.
- `check_schematic_source_parity.py` must pass after generated output; it proves
  that KiCad contains exactly the frozen components, identities, nets and pins.
- `check_pcb_constraints.py . --require-placement-ready` must pass before any
  manual or generated component placement. It checks modular constraint records,
  without forcing the agent to load one large planning file.
- `check_kicad.py` requires the installed KiCad CLI major and schematic
  `generator_version` to match `docs/kicad-toolchain.json`. A board must also
  be parseable by that CLI during its DRC gate. It tests disposable copies with
  KiCad's non-forced upgrade command: any required migration blocks the gate.
- Immediately after the first schematic symbol is placed or generated, run
  `python tools/pcb_design/check_kicad.py . --stage format`. Do this before
  adding further symbols, wires, or generated circuitry.
- Immediately after the first minimal PCB is created, run
  `python tools/pcb_design/check_kicad.py . --stage pcb-format`. Do this before
  adding footprints, placement, routing, or zones. After it passes, update the
  board from the approved schematic before placing any footprint.
- After schematic connectivity changes run
  `python tools/pcb_design/check_kicad.py . --stage schematic`.
- For a compact review artifact, export
  `python tools/pcb_design/export_electrical_manifest.py .`. Compare two
  revisions with `diff_electrical_manifest.py`; the manifest never replaces
  the KiCad schematic or ERC review.
- `review_schematic_batch.py` also requires an accepted layout plan and recorded
  visual review, validates the JSON layout manifest, and checks that every
  electrical component is assigned to one functional block.
- Prefer the one-command batch review after a schematic change:
  `python tools/pcb_design/review_schematic_batch.py .`. Keep experiments and
  disposable probes only in ignored `scratch/`, never beside authoritative files.
- After PCB changes update from schematic, refill zones, then run the same tool
  with `--stage pcb`.
- After the PCB gate, run `python tools/pcb_design/generate_pcb_review.py .` and
  inspect the interactive BOM plus front/back SVG views. Record the human
  assembly review; visual output does not replace ERC, DRC, or functional proof.
- Do not advance phase with active ERC/DRC warnings. Justified exclusions must be
  explicit in KiCad and documented.

After meaningful work:

- update `docs/PROJECT_STATE.md`;
- append an event with `python tools/pcb_design/record_event.py .`;
- review `docs/LESSONS.md` and record reusable failures or preventive checks;
- commit the validated source state, then create evidence with
  `python tools/pcb_design/snapshot_project.py . --label LABEL`;
- commit the resulting snapshot evidence.

Before handoff or release, run:

`python tools/pcb_design/check_project.py . --strict` and the applicable
`check_kicad.py` gate.

Do not overwrite released hardware variants or manufacturing packages. Create a
new revision and preserve the former release.
