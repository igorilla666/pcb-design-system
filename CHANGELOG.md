# Changelog

## Unreleased - Fail-fast environment preflight

- New projects include `preflight.py`, which proves Python, worktree, writable
  Git metadata and identity, and the persistent component catalog before work.
- Online discovery and KiCad phases can require real HTTPS source access and
  the exact declared KiCad major; neither `curl` nor `wget` is required.
- Project-local catalog tools now resolve their bootstrap data correctly from
  both the framework checkout and initialized-project layouts.
- Framework test output is compact by default, and process guidance forbids
  using LLMs for deterministic tests or feeding raw transcripts into later runs.
- Preflight is now exclusively launcher/runner-owned: it lists required tools,
  asks the user to install missing requirements, and blocks agent creation on
  FAIL. Project agents are forbidden from rerunning or overriding it.
- Calling programs can pass the exact agent launcher to preflight, preventing a
  missing or non-executable Codex CLI from failing after the environment gate.

## 3.3.1 — Pre-synthesis reference-design authorization

- Custom LLM authorization now depends only on the approved human requirements,
  so it can be recorded before any circuit decision or electrical freeze exists.
- Synthesized freeze decisions must cite the earlier approval and collectively
  cover every requirement authorized for custom design.
- An end-to-end regression proves the order: warn, authorize, synthesize, bind
  decisions, then pass the electrical gate.

## 3.3.0 — Explicit choice when no reference design exists

- Every component records whether an official manufacturer reference design was
  found and where it was searched.
- When none exists, generation stops until a human either supplies a controlled
  reference design or explicitly authorizes a custom LLM circuit.
- Custom authorization is bound to a named human approval, explicit constraints
  and frozen design decisions; the new resolver records the choice atomically.

## 3.2.0 — Mandatory manufacturer implementation guidance

- Every schematic component must have a documented official search covering
  datasheet applications, reference designs, application notes and layout.
- Applicable recommendations are explicitly adopted, rejected as inapplicable,
  or deviated from with verified worst-case analysis and validation evidence.
- Manufacturer guidance is hash-bound into freeze, audit request and independent
  audit; missing coverage, unresolved deviations or later edits block generation.

## 3.1.0 — Persistent reviewed component evidence

- Reviewed project component records can be ingested atomically into the
  per-user catalog instead of being lost at the end of a design run.
- Official PDFs are verified against their recorded SHA-256 and retained once
  in a content-addressed local cache; future runs can locate them without a new
  download or full-document extraction.
- Recovery refuses missing, non-PDF, hash-mismatched and conflicting records,
  and reports component/source counts in catalog status.

## 3.0.0 — Evidence-bound schematic synthesis

- The approved human brief is a hashed input; freeze requirements and operating
  states must cover its requirements and scenarios exactly.
- Manufacturer sources are promoted locally and hash-bound. Numeric ranges,
  units, comparators and design-object coverage are checked mechanically.
- Independent audits run through an isolated-process interface and preserve a
  hash-bound request, structured evidence and complete command transcript.
- The authorized generator runner validates live gates, rolls back partial KiCad
  output, and requires exact frozen-source to exported-netlist parity.
- Regressions close the false PASS cases found after Run 003.

## 2.0.0 — Electrical freeze before KiCad generation

- `check_electrical_freeze.py` authorizes generation only when the v2 schematic
  source and synthesis freeze are mechanically complete and a separate audit
  passes against their exact hashes.
- The gate checks component/pin/net and stress bijection, controlled sources,
  whole-network power/current analyses, guaranteed input conditions, safe states,
  blockers, and audit independence/staleness.
- Tool policy rejects promoted generators that do not call the live electrical
  authorization guard before writing hardware.
- Regression tests preserve the blocking defects found by the four independent
  PIC-programmer Run 003 audits.

## 1.10.0 — Reproducible PCB visual review

- Every project carries the reviewed InteractiveHtmlBom 2.11.2 KiCad CLI subset
  and PcbDraw 1.2.0 renderer subset with licenses and provenance; runtime setup
  installs only pinned Pillow in an isolated environment.
- One command runs the KiCad PCB format gate and generates an interactive BOM,
  front/back PNG views, and a board/tool/artifact hash report.
- Visual evidence is explicitly separated from ERC, DRC, parity, and functional
  proof; only PcbDraw's portable `kicad-cli` renderer path is used.

This is a human summary. Read the newest entry; older entries are context, not
mandatory homework.

## 1.9.0 — Versioned component catalog

- The Windows launcher checks a hash-verified public catalog manifest on every
  start and falls back to the last valid local copy when offline.
- Public and personal SQLite databases are separate, so automatic updates never
  overwrite user records.
- Compact records require provenance and measurement conditions and must be
  exported into a project before authoritative schematic generation.
- A scheduled GitHub publisher ranks MPN use across licensed open-hardware BOMs
  and publishes only records reviewed against official manufacturer datasheets.

## 1.8.0 — Structured framework tests

- One runner separates fast, template, regression-fixture and optional KiCad
  integration suites and writes a short local report.
- The first regression fixture catches the invalid root-level PCB `uuid` token.

## 1.7.0 — Modular pre-placement constraints

- PCB constraints are eight small files, indexed by one short file.
- Netclasses, stackup, ground, mechanics, routing, thermal and test constraints
  must be accepted before placement.
- `check_pcb_constraints.py . --require-placement-ready` is the placement gate.

## 1.6.0 — Ground continuity before placement

- Plan reference layers, ground domains, safety keep-outs and return paths before
  placing components; inspect provisional zones after placement.

## 1.5.0 — PCB starts from schematic import

- Create/validate a minimal board, then use KiCad Update PCB from Schematic.
- Automation places imported footprints only; it never rebuilds mappings.

## 1.4.0 — Declarative generator inputs

- Separate electrical source, schematic layout and PCB placement inputs so a
  generator does not hide project decisions in Python code.

## 1.3.0 — Reproducible tools and KiCad version

- Only hash-recorded project tools may affect hardware.
- Historical scripts are quarantined; KiCad uses the declared major exactly.

## 1.2.0 and earlier — Foundation

- Git-backed project records, dependency boundary, KiCad format gates, electrical
  manifest and schematic readability review.
