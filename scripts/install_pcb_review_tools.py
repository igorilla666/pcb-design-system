#!/usr/bin/env python3
"""Prepare an isolated Pillow runtime for the vendored PCB review code."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import venv
from pathlib import Path


PILLOW_VERSION = "12.3.0"


class InstallError(RuntimeError):
    pass


def default_install_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "pcb-design-system" / "review-runtime"


def venv_python(root: Path) -> Path:
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=default_install_dir())
    args = parser.parse_args()
    target = args.target.expanduser().resolve()
    environment = target / "python-venv"
    target.mkdir(parents=True, exist_ok=True)
    if not venv_python(environment).is_file():
        venv.EnvBuilder(with_pip=True).create(environment)
    result = subprocess.run(
        [str(venv_python(environment)), "-m", "pip", "install", "--disable-pip-version-check", f"Pillow=={PILLOW_VERSION}"],
        text=True, capture_output=True, check=False,
    )
    if result.returncode != 0:
        raise InstallError(result.stderr.strip() or "Pillow runtime installation failed")
    version = subprocess.run(
        [str(venv_python(environment)), "-c", "import PIL; print(PIL.__version__)"],
        text=True, capture_output=True, check=True,
    ).stdout.strip()
    if version != PILLOW_VERSION:
        raise InstallError(f"Pillow version mismatch after install: {version}")
    receipt = {
        "schema_version": 2,
        "purpose": "Python runtime for project-vendored PCB review code",
        "python": str(venv_python(environment)),
        "pillow_version": version,
    }
    (target / "installed-runtime.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(f"PCB review runtime ready: {target}")
    print("InteractiveHtmlBom and PcbDraw code are already stored in the project.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (InstallError, OSError, subprocess.SubprocessError) as exc:
        print(f"PCB review runtime setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
