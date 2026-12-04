"""Mechanical rules of CODING_STANDARDS.md, checked on the source files instead of left to review.

Each rule reads the files (with ast for Python, as text for README.md), so a violation fails the tests (and the
pre-commit hook) on the spot.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "src" / "dss_inventory"
PACKAGE_PATHS = sorted(PACKAGE_DIR.rglob("*.py"))
README_PATH = ROOT / "README.md"
ENTRY_POINT_PATHS = sorted([*(ROOT / "scripts").glob("*.py"), *(ROOT / "examples").rglob("*.py")])
# The only third-party packages the library may import at load time (it runs in any DSS code env), besides itself
MODULE_RUNTIME_DEPENDENCIES = {"pandas", "packaging"}
# dataiku exists only inside DSS: the library imports it in this function of this file, when a dataset is written
DATAIKU_IMPORT_FUNCTION = "write_dss_datasets"
DATAIKU_IMPORT_PATH = PACKAGE_DIR / "outputs.py"
# Header row of the README table that defines each package status
STATUS_TABLE_HEADER = "| Status | Meaning |"
# Header row of the README table that defines each build outcome (last_build_outcome)
OUTCOME_TABLE_HEADER = "| Outcome | Meaning |"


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
        if "dss_inventory" in imported_roots(node):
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
        assert calls_logging_basic_config(tree), f"{path.name} uses dss_inventory but never calls logging.basicConfig"


@pytest.mark.skipif(sys.version_info < (3, 10), reason="sys.stdlib_module_names needs Python 3.10")
@pytest.mark.parametrize("path", PACKAGE_PATHS, ids=lambda path: path.relative_to(PACKAGE_DIR).as_posix())
def test_library_loads_with_its_dependencies_only(path: Path) -> None:
    allowed = set(sys.stdlib_module_names) | {"__future__", "dss_inventory"} | MODULE_RUNTIME_DEPENDENCIES
    third_party = set()
    for statement in parse(path).body:
        for root in imported_roots(statement):
            if root not in allowed:
                third_party.add(root)
    assert not third_party, (
        f"top-level imports of {sorted(third_party)}: import optional packages inside the function that uses them"
    )


def test_dataiku_is_imported_only_where_datasets_are_written() -> None:
    allowed_lines = []
    for node in parse(DATAIKU_IMPORT_PATH).body:
        if isinstance(node, ast.FunctionDef) and node.name == DATAIKU_IMPORT_FUNCTION:
            allowed_lines = dataiku_import_lines(node)
    assert allowed_lines, f"{DATAIKU_IMPORT_FUNCTION} no longer imports dataiku: update this rule"
    for path in PACKAGE_PATHS:
        expected = allowed_lines if path == DATAIKU_IMPORT_PATH else []
        assert dataiku_import_lines(parse(path)) == expected, f"{path.name} imports dataiku"


def module_constant_values(prefix: str) -> set[str]:
    """Values of the module-level constants of the library whose name starts with prefix (STATUS_...)."""
    values = set()
    for node in [statement for path in PACKAGE_PATHS for statement in parse(path).body]:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Constant):
            continue
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id.startswith(prefix):
                values.add(node.value.value)
    return values


def readme_table_values(table_header: str) -> set[str]:
    """Values in the first column of the README table under this header line (empty when the table is missing)."""
    values = set()
    in_table = False
    for line in README_PATH.read_text(encoding="utf-8").splitlines():
        if line.startswith(table_header):
            in_table = True
            continue
        if not in_table:
            continue
        if not line.startswith("|"):
            break
        first_cell = line.split("|")[1].strip()
        if first_cell.startswith("`"):
            values.add(first_cell.strip("`"))
    return values


def test_readme_defines_every_status() -> None:
    # Docs move with the code: whoever reads the packages dataset looks a status up in README.md
    assert module_constant_values("STATUS_"), "no STATUS_* constant found in the library: update this rule"
    assert readme_table_values(STATUS_TABLE_HEADER) == module_constant_values("STATUS_")


def test_readme_defines_every_build_outcome() -> None:
    # Whoever reads last_build_outcome in the configs dataset looks the value up in README.md
    assert module_constant_values("BUILD_OUTCOME_"), "no BUILD_OUTCOME_* constant in the library: update this rule"
    assert readme_table_values(OUTCOME_TABLE_HEADER) == module_constant_values("BUILD_OUTCOME_")
