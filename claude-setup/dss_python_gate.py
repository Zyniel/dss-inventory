"""PostToolUse quality gate for the dataiku-python-engineer subagent.

Claude Code runs this script after every Edit/Write and every Bash command.
It receives the hook event as JSON on stdin and checks the Python and Markdown
files of the project (CLAUDE_PROJECT_DIR):

1. Python-version gate: a Python file must parse and only use stdlib/typing
   features available on the DSS code-env Python (default 3.9).
2. Ruff, with the project's settings and excludes: after an Edit/Write, format the
   edited file and apply safe fixes; after Bash, only report on the files git sees
   as changed since the last commit or new. Markdown files are only formatted
   (their Python blocks). Files outside the project are skipped.

Exit codes (Claude Code PostToolUse contract):
    0 -> nothing to report (or no project file to check / tools unavailable)
    2 -> problems found; stderr is shown to the subagent so it fixes them

Configuration (environment variables):
    DSS_PYTHON_TARGET   Target interpreter version, e.g. "3.9" (default) or "3.11".
    DSS_GATE_SKIP_RUFF  Set to "1" to only run the Python-version gate.

Only the standard library is used, so it runs with any Python >= 3.9:
    uv run --no-project --quiet .claude/hooks/dss_python_gate.py
    python3 .claude/hooks/dss_python_gate.py
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

DEFAULT_TARGET = "3.9"
RUFF_TIMEOUT_SECONDS = 40
GIT_TIMEOUT_SECONDS = 10
# Suffixes of the files the gate checks: Python, and Markdown for its Python blocks.
CHECKED_SUFFIXES = (".py", ".md")

# Module-level names that do not exist before the given Python version.
# Key: (module, name). Value: (major, minor) where the name first appeared.
VERSIONED_IMPORTS: dict[tuple[str, str], tuple[int, int]] = {
    ("typing", "ParamSpec"): (3, 10),
    ("typing", "Concatenate"): (3, 10),
    ("typing", "TypeAlias"): (3, 10),
    ("typing", "TypeGuard"): (3, 10),
    ("typing", "is_typeddict"): (3, 10),
    ("typing", "Self"): (3, 11),
    ("typing", "LiteralString"): (3, 11),
    ("typing", "Never"): (3, 11),
    ("typing", "assert_never"): (3, 11),
    ("typing", "assert_type"): (3, 11),
    ("typing", "reveal_type"): (3, 11),
    ("typing", "Required"): (3, 11),
    ("typing", "NotRequired"): (3, 11),
    ("typing", "TypeVarTuple"): (3, 11),
    ("typing", "Unpack"): (3, 11),
    ("typing", "dataclass_transform"): (3, 11),
    ("typing", "override"): (3, 12),
    ("typing", "TypeIs"): (3, 13),
    ("typing", "ReadOnly"): (3, 13),
    ("itertools", "pairwise"): (3, 10),
    ("itertools", "batched"): (3, 12),
    ("datetime", "UTC"): (3, 11),
    ("asyncio", "TaskGroup"): (3, 11),
    ("asyncio", "timeout"): (3, 11),
    ("enum", "StrEnum"): (3, 11),
    ("contextlib", "chdir"): (3, 11),
    ("contextlib", "aclosing"): (3, 10),
}

# Whole modules that do not exist before the given Python version.
VERSIONED_MODULES: dict[str, tuple[int, int]] = {
    "tomllib": (3, 11),
    "wsgiref.types": (3, 11),
}

# Builtins that do not exist before the given Python version.
VERSIONED_BUILTINS: dict[str, tuple[int, int]] = {
    "ExceptionGroup": (3, 11),
    "BaseExceptionGroup": (3, 11),
    "aiter": (3, 10),
    "anext": (3, 10),
    "EncodingWarning": (3, 10),
}

# Keyword arguments that do not exist before the given Python version.
# Key: (callable name as written, keyword). Value: version introduced.
VERSIONED_KEYWORDS: dict[tuple[str, str], tuple[int, int]] = {
    ("zip", "strict"): (3, 10),
    ("dataclass", "slots"): (3, 10),
    ("dataclass", "kw_only"): (3, 10),
    ("dataclasses.dataclass", "slots"): (3, 10),
    ("dataclasses.dataclass", "kw_only"): (3, 10),
}


def parse_target_version(raw_value: str) -> tuple[int, int]:
    """Turn "3.9" into (3, 9). Falls back to the default on bad input."""
    parts = raw_value.strip().split(".")
    try:
        return int(parts[0]), int(parts[1])
    except (IndexError, ValueError):
        default_parts = DEFAULT_TARGET.split(".")
        return int(default_parts[0]), int(default_parts[1])


def format_version(version: tuple[int, int]) -> str:
    """Turn (3, 9) into "3.9"."""
    return f"{version[0]}.{version[1]}"


def dotted_name(node: ast.expr) -> str | None:
    """Return "a.b.c" for Name/Attribute chains, otherwise None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = dotted_name(node.value)
        if parent is None:
            return None
        return f"{parent}.{node.attr}"
    return None


def contains_pipe_union(node: ast.AST | None) -> bool:
    """Return True if an expression contains `X | Y` (PEP 604 union syntax)."""
    if node is None:
        return False
    for child in ast.walk(node):
        if isinstance(child, ast.BinOp) and isinstance(child.op, ast.BitOr):
            return True
    return False


def has_future_annotations(tree: ast.Module) -> bool:
    """Return True if the module starts with `from __future__ import annotations`."""
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom) and statement.module == "__future__":
            for alias in statement.names:
                if alias.name == "annotations":
                    return True
    return False


def collect_annotations(tree: ast.Module) -> list[ast.expr]:
    """Collect every annotation expression in the module."""
    annotations: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            all_args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            if node.args.vararg is not None:
                all_args.append(node.args.vararg)
            if node.args.kwarg is not None:
                all_args.append(node.args.kwarg)
            for argument in all_args:
                if argument.annotation is not None:
                    annotations.append(argument.annotation)
            if node.returns is not None:
                annotations.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
    return annotations


def check_python_version(
    source: str, file_label: str, target: tuple[int, int]
) -> list[str]:
    """Return human-readable problems for features newer than `target`."""
    target_label = format_version(target)
    findings: list[tuple[int, str]] = []

    # 1. Syntax gate: match/case, except*, PEP 695 generics, etc.
    try:
        tree = ast.parse(source, filename=file_label, feature_version=target)
    except SyntaxError as error:
        line_number = error.lineno or 0
        message = f"syntax not valid on Python {target_label}: {error.msg}"
        return [f"{file_label}:{line_number}: {message}"]

    for node in ast.walk(tree):
        # 2. Imports of modules or names that are too recent.
        if isinstance(node, ast.Import):
            for alias in node.names:
                introduced = VERSIONED_MODULES.get(alias.name)
                if introduced is not None and introduced > target:
                    required = format_version(introduced)
                    findings.append(
                        (
                            node.lineno,
                            f"module '{alias.name}' needs Python {required}",
                        )
                    )
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            introduced = VERSIONED_MODULES.get(node.module)
            if introduced is not None and introduced > target:
                required = format_version(introduced)
                findings.append(
                    (
                        node.lineno,
                        f"module '{node.module}' needs Python {required}",
                    )
                )
            for alias in node.names:
                introduced = VERSIONED_IMPORTS.get((node.module, alias.name))
                if introduced is not None and introduced > target:
                    required = format_version(introduced)
                    findings.append(
                        (
                            node.lineno,
                            f"'{node.module}.{alias.name}' needs Python {required}; "
                            "use typing_extensions or an equivalent",
                        )
                    )

        # 3. Attribute access such as datetime.UTC or itertools.pairwise.
        elif isinstance(node, ast.Attribute):
            full_name = dotted_name(node)
            if full_name is not None and "." in full_name:
                module_name, _, attribute_name = full_name.rpartition(".")
                introduced = VERSIONED_IMPORTS.get((module_name, attribute_name))
                if introduced is not None and introduced > target:
                    required = format_version(introduced)
                    findings.append(
                        (
                            node.lineno,
                            f"'{full_name}' needs Python {required}",
                        )
                    )

        # 4. Builtins such as ExceptionGroup.
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            introduced = VERSIONED_BUILTINS.get(node.id)
            if introduced is not None and introduced > target:
                required = format_version(introduced)
                findings.append(
                    (
                        node.lineno,
                        f"builtin '{node.id}' needs Python {required}",
                    )
                )

        # 5. Calls: zip(strict=True), dataclass(slots=True), isinstance(x, A | B).
        if isinstance(node, ast.Call):
            callable_name = dotted_name(node.func)
            if callable_name is None:
                continue
            for keyword in node.keywords:
                if keyword.arg is None:
                    continue
                introduced = VERSIONED_KEYWORDS.get((callable_name, keyword.arg))
                if introduced is not None and introduced > target:
                    required = format_version(introduced)
                    findings.append(
                        (
                            node.lineno,
                            f"'{callable_name}({keyword.arg}=...)' "
                            f"needs Python {required}",
                        )
                    )
            # The second argument of isinstance() is evaluated at runtime, even
            # with the __future__ import, so `A | B` there always needs 3.10+.
            is_type_check = callable_name in ("isinstance", "issubclass")
            if (
                is_type_check
                and len(node.args) == 2
                and contains_pipe_union(node.args[1])
                and target < (3, 10)
            ):
                findings.append(
                    (
                        node.lineno,
                        f"'{callable_name}(x, A | B)' needs Python 3.10; "
                        "use a tuple (A, B)",
                    )
                )

    # 6. PEP 604 unions in annotations without the __future__ import.
    if target < (3, 10) and not has_future_annotations(tree):
        for annotation in collect_annotations(tree):
            if contains_pipe_union(annotation):
                findings.append(
                    (
                        annotation.lineno,
                        "'X | Y' annotation fails at import time; add "
                        "'from __future__ import annotations' or use Optional/Union",
                    )
                )

    findings.sort(key=lambda finding: finding[0])
    problems: list[str] = []
    for line_number, message in findings:
        problems.append(
            f"{file_label}:{line_number}: {message} (target {target_label})"
        )
    return problems


def find_ruff(project_dir: Path) -> list[str] | None:
    """Locate ruff: project venv first, then PATH. None if not installed."""
    venv_candidates = [
        project_dir / ".venv" / "bin" / "ruff",
        project_dir / ".venv" / "Scripts" / "ruff.exe",
    ]
    for candidate in venv_candidates:
        if candidate.is_file():
            return [str(candidate)]
    ruff_on_path = shutil.which("ruff")
    if ruff_on_path is not None:
        return [ruff_on_path]
    return None


def run_ruff(
    ruff_command: list[str], file_paths: list[Path], project_dir: Path, fix: bool
) -> list[str]:
    """Run ruff on the files with the project's settings, return what is left.

    With fix, ruff formats the files and applies its safe fixes; without, it only
    reports. Markdown files are formatted (their Python blocks), not linted.
    --force-exclude leaves out the files the project's ruff settings exclude, even
    when they are named on the command line.
    """
    problems: list[str] = []

    format_arguments = ["format", "--force-exclude"]
    if not fix:
        format_arguments.append("--check")
    all_paths = [str(file_path) for file_path in file_paths]
    # ruff_command is a resolved executable path, the files come from the hook event
    # or from git.
    format_result = subprocess.run(  # noqa: S603
        [*ruff_command, *format_arguments, *all_paths],
        cwd=project_dir,
        capture_output=True,
        text=True,
        timeout=RUFF_TIMEOUT_SECONDS,
        check=False,
    )
    if format_result.returncode != 0:
        format_output = (format_result.stdout + format_result.stderr).strip()
        if fix:
            problems.append(f"ruff format failed:\n{format_output}")
        else:
            problems.append(f"ruff format would reformat:\n{format_output}")

    python_paths = [str(path) for path in file_paths if path.suffix == ".py"]
    if not python_paths:
        return problems
    check_arguments = ["check", "--force-exclude", "--output-format", "concise"]
    if fix:
        check_arguments.append("--fix")
    check_result = subprocess.run(  # noqa: S603
        [*ruff_command, *check_arguments, *python_paths],
        cwd=project_dir,
        capture_output=True,
        text=True,
        timeout=RUFF_TIMEOUT_SECONDS,
        check=False,
    )
    if check_result.returncode != 0:
        remaining_output = (check_result.stdout + check_result.stderr).strip()
        if fix:
            problems.append(
                f"ruff check found issues it could not fix:\n{remaining_output}"
            )
        else:
            problems.append(f"ruff check found issues:\n{remaining_output}")

    return problems


def list_changed_files(project_dir: Path) -> list[Path]:
    """Return the files git sees as changed since HEAD, or new and not ignored."""
    git_path = shutil.which("git")
    if git_path is None:
        return []
    git_listings = [
        ["diff", "--name-only", "--relative", "-z", "HEAD"],
        ["ls-files", "--others", "--exclude-standard", "-z"],
    ]
    file_paths: list[Path] = []
    for git_arguments in git_listings:
        # git_path is a resolved executable path, the arguments are fixed.
        result = subprocess.run(  # noqa: S603
            [git_path, *git_arguments],
            cwd=project_dir,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
        # Not a git repository, or no commit yet: nothing to compare with.
        if result.returncode != 0:
            continue
        for relative_path in result.stdout.split("\0"):
            if relative_path:
                file_paths.append(project_dir / relative_path)
    return file_paths


def read_hook_event() -> dict[str, Any] | None:
    """Read the hook event JSON from stdin; None when there is none."""
    raw_event = sys.stdin.read()
    if not raw_event.strip():
        return None
    try:
        event = json.loads(raw_event)
    except json.JSONDecodeError:
        return None
    if not isinstance(event, dict):
        return None
    return event


def edited_file_path(event: dict[str, Any]) -> Path | None:
    """Return the file an Edit/Write event changed, as an absolute path, if any."""
    tool_input = event.get("tool_input") or {}
    file_path_value = tool_input.get("file_path")
    if not file_path_value:
        return None
    file_path = Path(file_path_value)
    if not file_path.is_absolute():
        base_directory = Path(event.get("cwd") or Path.cwd())
        file_path = base_directory / file_path
    return file_path


def is_inside(file_path: Path, directory: Path) -> bool:
    """Return True if the file is in the directory or one of its sub-folders."""
    try:
        file_path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def main() -> int:
    """Entry point. Returns the process exit code."""
    event = read_hook_event()
    if event is None:
        return 0
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())

    # After Bash, report on every changed file (a command can write any of them) and
    # change none. After an edit, fix the edited file if it is one of the project's:
    # scratch files elsewhere follow no project's rules.
    if event.get("tool_name") == "Bash":
        candidate_paths = list_changed_files(project_dir)
        fix = False
        subject = "the files changed since the last commit"
    else:
        edited_path = edited_file_path(event)
        if edited_path is None or not is_inside(edited_path, project_dir):
            return 0
        candidate_paths = [edited_path]
        fix = True
        subject = str(edited_path)

    file_paths: list[Path] = []
    for candidate_path in candidate_paths:
        if candidate_path.suffix in CHECKED_SUFFIXES and candidate_path.is_file():
            file_paths.append(candidate_path)
    if not file_paths:
        return 0

    target = parse_target_version(os.environ.get("DSS_PYTHON_TARGET", DEFAULT_TARGET))
    problems: list[str] = []
    for file_path in file_paths:
        if file_path.suffix == ".py":
            source = file_path.read_text(encoding="utf-8")
            problems.extend(check_python_version(source, str(file_path), target))

    skip_ruff = os.environ.get("DSS_GATE_SKIP_RUFF") == "1"
    if not skip_ruff:
        ruff_command = find_ruff(project_dir)
        if ruff_command is not None:
            try:
                problems.extend(run_ruff(ruff_command, file_paths, project_dir, fix))
            except subprocess.TimeoutExpired:
                problems.append("ruff timed out; run it manually before reporting.")

    if not problems:
        return 0

    print(
        f"Quality gate failed for {subject}. Fix these before continuing:",
        file=sys.stderr,
    )
    for problem in problems:
        print(f"- {problem}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
