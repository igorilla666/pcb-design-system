#!/usr/bin/env python3
"""Verify that a PCB project environment is ready before expensive agent work."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path


DEFAULT_NETWORK_URL = "https://www.kicad.org/"
MINIMUM_PYTHON = (3, 10)


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def passed(name: str, detail: str) -> Check:
    return Check(name, "PASS", detail)


def failed(name: str, detail: str) -> Check:
    return Check(name, "FAIL", detail)


def skipped(name: str, detail: str) -> Check:
    return Check(name, "SKIP", detail)


def run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, check=False, capture_output=True, text=True)


def command_failure(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stderr or result.stdout or f"exit code {result.returncode}").strip()


def check_python() -> Check:
    actual = sys.version_info[:3]
    detail = f"{sys.executable} ({'.'.join(str(item) for item in actual)})"
    if actual < MINIMUM_PYTHON:
        return failed("python", f"Python {MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]}+ required; found {detail}")
    return passed("python", detail)


def writable_probe(path: Path, prefix: str) -> None:
    with tempfile.NamedTemporaryFile(prefix=prefix, dir=path) as handle:
        handle.write(b"pcb-design-system preflight\n")
        handle.flush()
        os.fsync(handle.fileno())


def check_worktree(root: Path) -> Check:
    if not root.is_dir():
        return failed("worktree", f"project directory does not exist: {root}")
    try:
        writable_probe(root, ".pcb-preflight-worktree-")
    except OSError as exc:
        return failed("worktree", f"project directory is not writable: {exc}")
    return passed("worktree", str(root))


def check_git(root: Path) -> Check:
    git = shutil.which("git")
    if not git:
        return failed("git", "git executable is not available on PATH")
    probe = run([git, "rev-parse", "--absolute-git-dir"], root)
    if probe.returncode != 0:
        return failed("git", f"not a usable Git worktree: {command_failure(probe)}")
    git_dir = Path(probe.stdout.strip()).expanduser().resolve()
    lock = git_dir / "index.lock"
    if lock.exists():
        return failed("git", f"stale or active Git lock exists: {lock}")
    identity = []
    for key in ("user.name", "user.email"):
        value = run([git, "config", "--get", key], root)
        if value.returncode != 0 or not value.stdout.strip():
            return failed("git", f"Git identity is incomplete: missing {key}")
        identity.append(value.stdout.strip())
    try:
        writable_probe(git_dir, ".pcb-preflight-git-")
    except OSError as exc:
        return failed("git", f"Git metadata is not writable ({git_dir}): {exc}")
    status = run([git, "status", "--porcelain"], root)
    if status.returncode != 0:
        return failed("git", f"git status failed: {command_failure(status)}")
    return passed("git", f"metadata writable; identity {identity[0]} <{identity[1]}>")


def check_catalog(root: Path, cache_dir: Path | None) -> Check:
    script = root / "tools" / "pcb_design" / "component_catalog.py"
    if not script.is_file():
        return failed("catalog", f"missing project-local tool: {script.relative_to(root)}")
    command = [sys.executable, str(script)]
    if cache_dir is not None:
        command.extend(["--cache-dir", str(cache_dir.expanduser().resolve())])
    command.append("status")
    result = run(command, root)
    if result.returncode != 0:
        return failed("catalog", command_failure(result))
    try:
        value = json.loads(result.stdout)
        personal = int(value["personal_components"])
        public = int(value["public_components"])
        documents = int(value.get("cached_source_documents", 0))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        return failed("catalog", f"invalid status response: {exc}")
    return passed("catalog", f"{personal} personal, {public} public, {documents} cached source documents")


def check_network(urls: list[str], timeout: float, required: bool) -> list[Check]:
    if not required:
        return [skipped("network", "not required for this phase; pass --require-network before online discovery")]
    checks = []
    for url in urls or [DEFAULT_NETWORK_URL]:
        request = urllib.request.Request(url, headers={"User-Agent": "pcb-design-system-preflight/1"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                response.read(1)
                status = getattr(response, "status", 200)
        except (OSError, urllib.error.URLError, urllib.error.HTTPError) as exc:
            checks.append(failed("network", f"HTTPS access failed for {url}: {exc}"))
        else:
            checks.append(passed("network", f"HTTPS {status}: {url}"))
    return checks


def check_kicad(root: Path, explicit: Path | None, required: bool) -> Check:
    if not required:
        return skipped("kicad", "not required for this phase; pass --require-kicad before KiCad work")
    try:
        from check_kicad import find_cli, required_major

        major = required_major(root)
        cli = find_cli(explicit, major)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        return failed("kicad", str(exc))
    return passed("kicad", f"KiCad {major}: {cli}")


def check_agent_launcher(explicit: Path | None) -> Check:
    if explicit is None:
        return skipped("agent-launcher", "not requested by this launcher")
    launcher = explicit.expanduser().resolve()
    if not launcher.is_file():
        return failed("agent-launcher", f"Codex launcher does not exist: {launcher}")
    if os.name != "nt" and not os.access(launcher, os.X_OK):
        return failed("agent-launcher", f"Codex launcher is not executable: {launcher}")
    return passed("agent-launcher", str(launcher))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", nargs="?", type=Path, default=Path("."))
    parser.add_argument("--cache-dir", type=Path, help="Override the per-user component catalog cache")
    parser.add_argument("--require-network", action="store_true", help="Fail unless every HTTPS probe succeeds")
    parser.add_argument("--network-url", action="append", default=[], help="HTTPS URL to probe; repeat as needed")
    parser.add_argument("--timeout", type=float, default=5.0, help="Per-URL network timeout in seconds")
    parser.add_argument("--require-kicad", action="store_true", help="Fail unless the declared KiCad major is available")
    parser.add_argument("--kicad-cli", type=Path, help="Explicit kicad-cli candidate")
    parser.add_argument("--agent-launcher", type=Path, help="Codex/agent launcher required by the calling program")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable results")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    root = args.project.expanduser().resolve()
    required = ["Python 3.10+", "Git con identita e metadati scrivibili", "catalogo componenti locale"]
    if args.require_network:
        required.append("accesso HTTPS alle fonti richieste")
    if args.require_kicad:
        required.append("kicad-cli della major dichiarata")
    if args.agent_launcher:
        required.append("launcher Codex eseguibile")
    if not args.json:
        print("Required tools before the program can start: " + "; ".join(required))
    checks = [check_python(), check_worktree(root), check_git(root), check_catalog(root, args.cache_dir)]
    checks.extend(check_network(args.network_url, args.timeout, args.require_network))
    checks.append(check_kicad(root, args.kicad_cli, args.require_kicad))
    checks.append(check_agent_launcher(args.agent_launcher))
    ok = all(item.status != "FAIL" for item in checks)
    if args.json:
        print(json.dumps({"status": "PASS" if ok else "FAIL", "checks": [asdict(item) for item in checks]}, indent=2))
    else:
        print(f"PCB environment preflight: {'PASS' if ok else 'FAIL'}")
        for item in checks:
            print(f"- {item.name}: {item.status} - {item.detail}")
        if not ok:
            print("USER ACTION REQUIRED: install or configure every failed requirement, then rerun preflight.")
            print("The program and every LLM phase must remain stopped until PASS.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
