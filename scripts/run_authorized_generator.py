#!/usr/bin/env python3
"""Run a registered schematic generator transactionally behind all live gates."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from check_electrical_freeze import require_generation_authorized


SCRIPT_DIR = Path(__file__).resolve().parent
SKIP_PARTS = {".git", "build", "manufacturing"}


def hardware_files(root: Path) -> dict[Path, bytes]:
    return {
        path: path.read_bytes()
        for path in root.rglob("*.kicad_*")
        if not any(part in SKIP_PARTS for part in path.relative_to(root).parts)
    }


def rollback(root: Path, before: dict[Path, bytes]) -> None:
    current = set(hardware_files(root))
    for path in current - set(before):
        path.unlink()
    for path, content in before.items():
        if not path.is_file() or path.read_bytes() != content:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)


def generator_path(root: Path, command: list[str]) -> Path | None:
    candidates = command[1:2] if command and Path(command[0]).name.lower().startswith("python") else command[:1]
    if not candidates:
        return None
    candidate = Path(candidates[0])
    candidate = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()
    generators = (root / "tools" / "pcb_design" / "generators").resolve()
    try:
        candidate.relative_to(generators)
    except ValueError:
        return None
    return candidate if candidate.is_file() and candidate.suffix == ".py" else None


def run(command: list[str], root: Path) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    tools = str(root / "tools" / "pcb_design")
    environment["PYTHONPATH"] = tools + (os.pathsep + environment["PYTHONPATH"] if environment.get("PYTHONPATH") else "")
    return subprocess.run(command, cwd=root, env=environment, check=False, capture_output=True, text=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Use -- before the registered generator command")
    args = parser.parse_args()
    root = args.project.expanduser().resolve()
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    generator = generator_path(root, command)
    if generator is None:
        print("Authorized generator: FAIL\n- command must invoke a Python file below tools/pcb_design/generators/")
        return 1

    try:
        gate = require_generation_authorized(root)
    except Exception as exc:
        print(f"Authorized generator: BLOCKED\n- {exc}")
        return 1
    policy = run([sys.executable, str(SCRIPT_DIR / "check_tool_policy.py"), "."], root)
    if policy.returncode != 0:
        print("Authorized generator: BLOCKED\n" + (policy.stdout + policy.stderr).strip())
        return 1

    before = hardware_files(root)
    generated = run(command, root)
    stages: list[tuple[str, subprocess.CompletedProcess[str]]] = [("generator", generated)]
    if generated.returncode == 0:
        stages.append(("kicad", run([sys.executable, str(SCRIPT_DIR / "check_kicad.py"), ".", "--stage", "schematic"], root)))
    if all(result.returncode == 0 for _, result in stages):
        stages.append(("parity", run([sys.executable, str(SCRIPT_DIR / "check_schematic_source_parity.py"), "."], root)))

    passed = len(stages) == 3 and all(result.returncode == 0 for _, result in stages)
    if not passed:
        rollback(root, before)
    after = hardware_files(root)
    report = {
        "format": "pcb-design-system/authorized-generation/v1",
        "status": "pass" if passed else "fail",
        "generator": generator.relative_to(root).as_posix(),
        "gate_hashes": {
            "design_brief_sha256": gate.get("design_brief_sha256"),
            "schematic_source_sha256": gate.get("schematic_source_sha256"),
            "freeze_sha256": gate.get("freeze_sha256"),
        },
        "outputs": {
            path.relative_to(root).as_posix(): hashlib.sha256(content).hexdigest()
            for path, content in sorted(after.items(), key=lambda item: str(item[0]))
        },
        "rolled_back": not passed,
        "stages": [
            {"name": name, "returncode": result.returncode, "output": (result.stdout + result.stderr).strip()}
            for name, result in stages
        ],
    }
    destination = root / "build" / "pcb-design-check" / "authorized-generation.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Authorized generator: {'PASS' if passed else 'FAIL — OUTPUT ROLLED BACK'}")
    print(f"Report: {destination}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
