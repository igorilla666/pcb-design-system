# Working map

Read this page first; do not load every project document at once.

1. **Human brief:** record the original request and clarifications in
   `design-brief.json`; approve it only with no open questions.
2. **Electrical freeze:** complete v3 `schematic-source.json` and v2
   `electrical-freeze.json` using hash-bound local sources.
3. **Independent audit:** prepare the request and run `run_independent_audit.py`
   in a separate context; `check_electrical_freeze.py` must authorize generation.
4. **Schematic:** use `run_authorized_generator.py`; it rolls back failed output
   and requires exact source/netlist parity.
5. **PCB import:** minimal board → format gate → Update PCB from Schematic.
6. **Placement:** read `pcb-layout.json`, then only the constraint modules needed
   from `pcb-constraints/index.json`; the placement-ready gate requires all to
   be accepted.
7. **Routing/review:** focus on ground, netclasses, routing and power/thermal.

Record the current phase and open risks in `PROJECT_STATE.md`. This project keeps
the process version recorded at initialization; adopt later framework features
deliberately rather than changing workflows mid-revision.
