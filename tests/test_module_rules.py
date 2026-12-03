"""Mechanical rules of CODING_STANDARDS.md, checked on the source files instead of left to review.

Each rule reads the files with ast, so a violation fails the tests (and the pre-commit hook) on the spot.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "codeenv_inventory.py"
ENTRY_POINT_PATHS = sorted([*(ROOT / "scripts").glob("*.py"), *(ROOT / "dss").glob("*.py")])
# The only third-party package the module may import at load time (it runs in any DSS code env)
MODULE_RUNTIME_DEPENDENCIES = {"pandas"}
# dataiku exists only inside DSS: the module imports it in this function, when a dataset is written
DATAIKU_IMPORT_FUNCTION = "write_dss_datasets"


def parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def imported_roots(node: ast.AST) -> list[str]:
    """Top-level package names an import statement loads ('dataiku' for 'import dataiku.core')."""
    if isinstance(node, ast.Import):
        return [alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
        return [node.module.split(".")[0]]
    return []


def imports_module(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if "codeenv_inventory" in imported_roots(node):
            return True
    return False


def calls_logging_basic_config(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        receiver = node.func.value
        if node.func.attr == "basicConfig" and isinstance(receiver, ast.Name) and receiver.id == "logging":
            return True
    return False


def dataiku_import_lines(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if "dataiku" in imported_roots(node):
            lines.append(node.lineno)
    return lines


@pytest.mark.parametrize("path", ENTRY_POINT_PATHS, ids=lambda path: path.name)
def test_entry_points_that_use_the_module_configure_logging(path: Path) -> None:
    # The module only logs: without basicConfig an entry point would show no progress at all
    tree = parse(path)
    if imports_module(tree):
        assert calls_logging_basic_config(tree), (
            f"{path.name} uses codeenv_inventory but never calls logging.basicConfig"
        )


@pytest.mark.skipif(sys.version_info < (3, 10), reason="sys.stdlib_module_names needs Python 3.10")
def test_module_loads_with_pandas_only() -> None:
    standard_library = set(sys.stdlib_module_names) | {"__future__"}
    third_party = set()
    for statement in parse(MODULE_PATH).body:
        for root in imported_roots(statement):
            if root not in standard_library:
                third_party.add(root)
    assert third_party <= MODULE_RUNTIME_DEPENDENCIES, (
        f"top-level imports of {sorted(third_party - MODULE_RUNTIME_DEPENDENCIES)}: import optional packages "
        "inside the function that uses them"
    )


def test_dataiku_is_imported_only_where_datasets_are_written() -> None:
    tree = parse(MODULE_PATH)
    allowed_lines = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == DATAIKU_IMPORT_FUNCTION:
            allowed_lines = dataiku_import_lines(node)
    assert allowed_lines, f"{DATAIKU_IMPORT_FUNCTION} no longer imports dataiku: update this rule"
    assert dataiku_import_lines(tree) == allowed_lines
