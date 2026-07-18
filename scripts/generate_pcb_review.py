#!/usr/bin/env python3
"""Generate InteractiveHtmlBom and PcbDraw review evidence for one KiCad PCB."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path


SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[2] if (SCRIPT.parents[2] / "dependencies").is_dir() else SCRIPT.parents[1]
LOCK = ROOT / "dependencies" / "pcb-review-tools.lock.json"


class ReviewError(RuntimeError):
    pass


def default_tools_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "pcb-design-system" / "review-runtime"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_board(project: Path, requested: Path | None) -> Path:
    if requested:
        board = requested if requested.is_absolute() else project / requested
        if not board.is_file():
            raise ReviewError(f"PCB file not found: {board}")
        return board.resolve()
    boards = sorted(path for path in project.glob("*.kicad_pcb") if path.is_file())
    if len(boards) != 1:
        raise ReviewError(f"expected exactly one root KiCad PCB, found {len(boards)}; pass --board")
    return boards[0].resolve()


def installed_runtime(root: Path) -> tuple[Path, dict]:
    receipt_path = root / "installed-runtime.json"
    if not receipt_path.is_file():
        raise ReviewError(
            "review runtime is not ready; run python tools/pcb_design/install_pcb_review_tools.py"
        )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    runtime_python = Path(receipt["python"])
    if receipt.get("pillow_version") != "12.3.0" or not runtime_python.is_file():
        raise ReviewError("review-runtime receipt is invalid; prepare it again")
    return runtime_python, receipt


def run(command: list[str], *, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(command, text=True, capture_output=True, check=False, env=env)
    if result.returncode != 0:
        details = (result.stderr or result.stdout).strip()
        raise ReviewError(f"command failed ({result.returncode}): {details}")
    return result.stdout.strip()


def require_version(output: str, expected: str, tool: str) -> None:
    found = re.search(r"(?<!\d)(\d+\.\d+\.\d+)(?!\d)", output)
    if not found or found.group(1) != expected:
        raise ReviewError(f"{tool} version mismatch: expected {expected}, got {output!r}")


def validate_artifact(path: Path, marker: bytes) -> dict[str, object]:
    if not path.is_file() or path.stat().st_size == 0:
        raise ReviewError(f"missing or empty review artifact: {path.name}")
    sample = path.read_bytes()[:4096].lower()
    if marker.lower() not in sample:
        raise ReviewError(f"unexpected review artifact format: {path.name}")
    return {"path": path.name, "bytes": path.stat().st_size, "sha256": sha256(path)}


def extra_fields(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None:
        return {}
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ReviewError(f"cannot parse extra-data XML/netlist: {exc}") from exc
    output: dict[str, dict[str, str]] = {}
    for component in root.findall("./components/comp"):
        ref = component.get("ref", "").strip()
        if not ref:
            continue
        fields = {
            field.get("name", "").strip(): (field.text or "").strip()
            for field in component.findall("./fields/field") if field.get("name", "").strip()
        }
        output[ref] = fields
    return output


def build_ibom_input(position_csv: Path, destination: Path, board: Path, field_file: Path | None) -> int:
    fields_by_ref = extra_fields(field_file)
    with position_csv.open("r", encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    if not rows:
        raise ReviewError("KiCad position export contains no components")
    points: list[tuple[float, float]] = []
    footprints = []
    components = []
    for row in rows:
        try:
            ref = row["Ref"].strip()
            x, y = float(row["PosX"]), float(row["PosY"])
            angle = float(row["Rot"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ReviewError(f"invalid KiCad position row: {row}") from exc
        layer = "F" if row.get("Side", "").casefold() == "top" else "B"
        center = [x, y]
        points.append((x, y))
        footprints.append({
            "ref": ref, "center": center,
            "bbox": {"pos": center, "relpos": [0.0, 0.0], "size": [2.0, 2.0], "angle": angle},
            "pads": [], "drawings": [], "layer": layer,
        })
        components.append({
            "ref": ref, "val": row.get("Val", ""), "footprint": row.get("Package", ""),
            "layer": layer, "attr": "", "extra_fields": fields_by_ref.get(ref, {}),
        })
    margin = 5.0
    xs, ys = [point[0] for point in points], [point[1] for point in points]
    payload = {
        "spec_version": 1,
        "pcbdata": {
            "edges_bbox": {"minx": min(xs) - margin, "miny": min(ys) - margin,
                           "maxx": max(xs) + margin, "maxy": max(ys) + margin},
            "edges": [],
            "drawings": {"silkscreen": {"F": [], "B": []}, "fabrication": {"F": [], "B": []}},
            "footprints": footprints,
            "metadata": {"title": board.stem, "revision": "", "company": "", "date": ""},
            "nets": [],
        },
        "components": components,
    }
    destination.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return len(components)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--board", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--tools-dir", type=Path, default=default_tools_dir())
    parser.add_argument("--kicad-cli", type=Path, help="Exact declared-major kicad-cli or wrapper")
    parser.add_argument("--extra-data-file", type=Path, help="KiCad XML/netlist with extra BOM fields")
    args = parser.parse_args()
    project = args.project.expanduser().resolve()
    if not project.is_dir():
        raise ReviewError(f"project directory not found: {project}")
    board = find_board(project, args.board)
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    ibom_info = lock["tools"]["interactive_html_bom"]
    pcbdraw_info = lock["tools"]["pcbdraw"]
    runtime_python, _receipt = installed_runtime(args.tools_dir.expanduser().resolve())
    ibom_script = ROOT / "third_party" / "interactive_html_bom" / "InteractiveHtmlBom" / "generate_interactive_bom.py"
    pcbdraw_module = ROOT / "third_party" / "pcbdraw" / "pcbdraw_renderer.py"
    if not ibom_script.is_file() or not pcbdraw_module.is_file():
        raise ReviewError("vendored PCB review code is missing from the project")
    environment = os.environ.copy()
    environment["INTERACTIVE_HTML_BOM_NO_DISPLAY"] = "1"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    require_version(run([str(runtime_python), str(ibom_script), "--version"], env=environment), ibom_info["version"], "InteractiveHtmlBom")

    checker = project / "tools" / "pcb_design" / "check_kicad.py"
    if not checker.is_file():
        raise ReviewError("project-local check_kicad.py is required before visual review")
    gate_command = [sys.executable, str(checker), str(project), "--stage", "pcb-format"]
    if args.kicad_cli:
        gate_command.extend(["--kicad-cli", str(args.kicad_cli.expanduser().resolve())])
    run(gate_command)
    kicad_cli = args.kicad_cli.expanduser().resolve() if args.kicad_cli else None
    if kicad_cli is None:
        found = shutil.which("kicad-cli")
        if not found:
            raise ReviewError("kicad-cli passed the gate but is not available to PcbDraw")
        kicad_cli = Path(found).resolve()
    render_environment = os.environ.copy()
    render_environment["PYTHONDONTWRITEBYTECODE"] = "1"
    render_environment["PATH"] = str(kicad_cli.parent) + os.pathsep + render_environment.get("PATH", "")
    render_environment["PYTHONPATH"] = str(pcbdraw_module.parent)
    kicad_version = run([str(kicad_cli), "version"])

    output = (args.output or project / "build" / "pcb-review").expanduser().resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pcb-review-", dir=output) as temporary:
        staging = Path(temporary)
        positions = staging / "positions.csv"
        run([
            str(kicad_cli), "pcb", "export", "pos", "--format", "csv", "--units", "mm",
            "--side", "both", "--output", str(positions), str(board),
        ])
        generic_input = staging / "ibom-input.json"
        component_count = build_ibom_input(
            positions, generic_input, board,
            args.extra_data_file.expanduser().resolve() if args.extra_data_file else None,
        )
        ibom_command = [
            str(runtime_python), str(ibom_script), str(generic_input), "--no-browser", "--no-compression",
            "--include-nets", "--dest-dir", str(staging), "--name-format", "ibom",
            "--extra-fields", "MPN,Manufacturer,Datasheet",
        ]
        run(ibom_command, env=environment)
        render_code = (
            "from pcbdraw_renderer import RenderAction,Side,renderBoard;import sys;"
            "renderBoard(sys.argv[1],RenderAction(side=Side[sys.argv[3]],raytraced=False,orthographic=True))"
            ".save(sys.argv[2])"
        )
        run([str(runtime_python), "-c", render_code, str(board), str(staging / "pcb-front.png"), "FRONT"], env=render_environment)
        run([str(runtime_python), "-c", render_code, str(board), str(staging / "pcb-back.png"), "BACK"], env=render_environment)
        artifacts = [
            validate_artifact(staging / "ibom.html", b"<html"),
            validate_artifact(staging / "pcb-front.png", b"\x89PNG"),
            validate_artifact(staging / "pcb-back.png", b"\x89PNG"),
        ]
        for item in artifacts:
            source = staging / str(item["path"])
            source.replace(output / source.name)
    report = {
        "schema_version": 1,
        "board": board.relative_to(project).as_posix(),
        "board_sha256": sha256(board),
        "component_count": component_count,
        "interactive_bom_geometry": "component centers and approximate 2 mm boxes from exact KiCad position export; board imagery is supplied separately by PcbDraw",
        "purpose": "human assembly and PCB visual review evidence; not ERC/DRC or functional proof",
        "tools": {
            "interactive_html_bom": {
                "version": ibom_info["version"], "source_commit": ibom_info["source_commit"],
                "integration": "vendored KiCad CLI subset",
            },
            "pcbdraw": {
                "version": pcbdraw_info["version"], "source_commit": pcbdraw_info["source_commit"],
                "integration": "vendored renderer subset", "kicad_cli": str(kicad_cli), "kicad_version": kicad_version,
            },
        },
        "artifacts": artifacts,
    }
    (output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"PCB visual review: PASS ({output})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ReviewError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"PCB visual review: FAIL\n- {exc}", file=sys.stderr)
        sys.exit(1)
