#!/usr/bin/env python3
"""Validate which project scripts are approved for authoritative hardware work."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
from pathlib import Path


MANIFEST = Path("docs/tooling-manifest.json")
TOOLS = Path("tools/pcb_design")
REQUIRED_KEYS = {"path", "purpose", "status", "sha256", "review_evidence"}


def calls_in_scope(scope: ast.AST) -> list[ast.Call]:
    calls: list[ast.Call] = []

    def visit(node: ast.AST, *, root: bool = False) -> None:
        if not root and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            return
        if isinstance(node, ast.Call):
            calls.append(node)
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(scope, root=True)
    return calls


def is_guard(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Name) and call.func.id == "require_generation_authorized"


def is_possible_write(call: ast.Call) -> bool:
    if isinstance(call.func, ast.Name) and call.func.id == "open":
        mode_node = call.args[1] if len(call.args) > 1 else next(
            (keyword.value for keyword in call.keywords if keyword.arg == "mode"), None
        )
        mode = mode_node.value if isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str) else "r"
        return any(marker in mode for marker in "wax+")
    if isinstance(call.func, ast.Attribute):
        return call.func.attr in {
            "write", "writelines", "write_text", "write_bytes", "replace", "rename",
            "save", "touch", "copy", "copy2", "copyfile", "move", "run", "call", "Popen",
        }
    return False


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    root = args.project.expanduser().resolve()
    manifest_path = root / MANIFEST
    if not manifest_path.is_file():
        print(f"Tool policy: FAIL\n- missing: {MANIFEST}")
        return 1
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = data["tools"]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"Tool policy: FAIL\n- invalid manifest: {exc}")
        return 1
    errors: list[str] = []
    recorded: dict[str, dict[str, object]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not REQUIRED_KEYS.issubset(entry):
            errors.append("each manifest entry needs path, purpose, status, sha256, and review_evidence")
            continue
        path = entry["path"]
        if not isinstance(path, str) or not path.startswith("tools/pcb_design/"):
            errors.append("tool paths must remain below tools/pcb_design/")
            continue
        recorded[path] = entry

    tools_root = root / TOOLS
    for tool in sorted(tools_root.rglob("*.py")) if tools_root.is_dir() else []:
        relative = tool.relative_to(root).as_posix()
        entry = recorded.get(relative)
        if entry is None:
            errors.append(f"unregistered tool: {relative}")
            continue
        if entry["sha256"] != digest(tool):
            errors.append(f"hash differs from reviewed manifest: {relative}")
        status = entry["status"]
        if relative.startswith("tools/pcb_design/legacy/") and status != "quarantined":
            errors.append(f"legacy tool must be quarantined until promoted: {relative}")
        elif not relative.startswith("tools/pcb_design/legacy/") and status != "approved":
            errors.append(f"authoritative tool is not approved: {relative}")

        generator_relative = tool.relative_to(tools_root).as_posix()
        if generator_relative.startswith("generators/") and not tool.name.startswith(("_", "test_")):
            try:
                tree = ast.parse(tool.read_text(encoding="utf-8"), filename=str(tool))
            except (OSError, SyntaxError) as exc:
                errors.append(f"cannot audit generator guard: {relative}: {exc}")
                continue
            imported_guard = any(
                isinstance(node, ast.ImportFrom)
                and node.module == "check_electrical_freeze"
                and any(alias.name == "require_generation_authorized" for alias in node.names)
                for node in ast.walk(tree)
            )
            called_guard = any(is_guard(node) for node in ast.walk(tree) if isinstance(node, ast.Call))
            if not imported_guard or not called_guard:
                errors.append(
                    f"generator lacks mandatory electrical-freeze guard: {relative}; "
                    "import and call require_generation_authorized(project) before writes"
                )
            else:
                scopes: list[ast.AST] = [tree] + [
                    node for node in ast.walk(tree)
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                ]
                for scope in scopes:
                    calls = calls_in_scope(scope)
                    write_lines = [call.lineno for call in calls if is_possible_write(call)]
                    guard_lines = [call.lineno for call in calls if is_guard(call)]
                    if write_lines and (not guard_lines or min(guard_lines) > min(write_lines)):
                        name = getattr(scope, "name", "module")
                        errors.append(
                            f"generator scope {name} writes without a preceding electrical-freeze guard: {relative}"
                        )

    for path, entry in recorded.items():
        if not (root / path).is_file():
            errors.append(f"manifest references missing tool: {path}")
        if entry.get("status") not in {"approved", "quarantined"}:
            errors.append(f"invalid tool status: {path}")
    if errors:
        print("Tool policy: FAIL")
        print("\n".join(f"- {error}" for error in errors))
        return 1
    approved = sum(entry["status"] == "approved" for entry in recorded.values())
    quarantined = sum(entry["status"] == "quarantined" for entry in recorded.values())
    print(f"Tool policy: PASS ({approved} approved, {quarantined} quarantined)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
