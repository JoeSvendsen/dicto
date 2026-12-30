"""AST-тест границы платформенного слоя dicto/platform/ (S2)."""

from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DICTO_DIR = PROJECT_ROOT / "dicto"

FORBIDDEN_IMPORTS = {
    "winreg",
    "winsound",
    "win32gui",
    "win32process",
    "win32clipboard",
    "win32api",
    "win32con",
    "keyboard",
}


def _is_win32_impl(path: Path) -> bool:
    rel = path.relative_to(DICTO_DIR).as_posix()
    return rel.startswith("platform/win32")


def test_no_platform_leaks_outside_win32_adapter():
    violations: list[str] = []

    for py_file in sorted(DICTO_DIR.rglob("*.py")):
        if _is_win32_impl(py_file):
            continue
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top in FORBIDDEN_IMPORTS:
                        violations.append(f"{rel}:{node.lineno}: запрещённый import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    top = node.module.split(".")[0]
                    if top in FORBIDDEN_IMPORTS:
                        violations.append(f"{rel}:{node.lineno}: запрещённый from {node.module} import ...")
            elif isinstance(node, ast.Attribute):
                if node.attr in ("windll", "WinDLL") and isinstance(node.value, ast.Name) and node.value.id == "ctypes":
                    violations.append(f"{rel}:{node.lineno}: запрещённый ctypes.{node.attr}")
                if node.attr == "startfile" and isinstance(node.value, ast.Name) and node.value.id == "os":
                    violations.append(f"{rel}:{node.lineno}: запрещённый os.startfile")

        # Запрет os.chdir на уровне модуля
        for stmt in tree.body:
            if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
                func = stmt.value.func
                if isinstance(func, ast.Attribute) and func.attr == "chdir" and isinstance(func.value, ast.Name) and func.value.id == "os":
                    violations.append(f"{rel}:{stmt.lineno}: запрещённый os.chdir на уровне модуля")

    assert not violations, "Нарушения границы dicto/platform/:\n" + "\n".join(violations)
