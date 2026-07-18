# PCB visual review

The framework carries the required code from two pinned upstream tools behind
one project-local command. InteractiveHtmlBom creates an inspectable component/BOM view; PcbDraw
creates front and back PNG views through its KiCad CLI renderer. Their output is review evidence, never a
replacement for KiCad ERC, DRC, schematic/PCB parity, or functional testing.

Install the exact approved releases once per user:

```bash
python tools/pcb_design/install_pcb_review_tools.py
```

InteractiveHtmlBom and PcbDraw are not downloaded or cloned at project runtime:
their reviewed subsets and MIT licenses are in `third_party/`. The setup command
creates an isolated Python environment containing only pinned Pillow, needed to
crop and save PNG files, and writes a runtime receipt. It does not install either
upstream project into KiCad or into the system Python.

After the project PCB format gate passes, generate the review package:

```bash
python tools/pcb_design/generate_pcb_review.py .
```

For a project with multiple root boards, pass `--board path/to/board.kicad_pcb`.
Pass `--extra-data-file path/to/netlist.xml` when MPN, manufacturer, or datasheet
fields are available only in an exported KiCad XML/netlist.

The ignored `build/pcb-review/` directory contains:

- `ibom.html`, with searchable references, values, footprints, positions and
  selected extra fields;
- `pcb-front.png` and `pcb-back.png`, rendered from the project board and its
  approved KiCad 3D model dependencies;
- `report.json`, tying every artifact hash to the board hash and exact tool
  versions.

Review the outputs manually for missing or duplicated references, DNP handling,
polarized-component orientation, connector orientation, component side, and
assembly accessibility. Record the result in `docs/PROJECT_LOG.md`. Only
PcbDraw's `renderer` path is used: it works through the exact declared
`kicad-cli` and avoids its separate `pcbnew`/SVG-library path, which is not
portable in the isolated KiCad AppImage test environment.

Because the AppImage does not expose `pcbnew`, the InteractiveHtmlBom adapter
uses KiCad's exact CSV position export and an optional XML/netlist. Component
centers and 2 mm selection boxes are interactive; the detailed board image is
the paired PcbDraw PNG. This deliberate reduced geometry is stated in
`report.json` instead of pretending to be a full `pcbnew` rendering.
