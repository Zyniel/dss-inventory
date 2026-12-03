"""Run every check a change must pass: lint, format, types, and the tests on each supported runtime.

    uv run scripts/check.py           # all checks (the git pre-commit hook runs this)
    uv run scripts/check.py --quick   # lint, format, types and tests on the dev Python only

The full run adds the tests on Python 3.9, alone and with the oldest supported pandas (1.3.5),
the way a recipe in an older DSS code env would run the module.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time

QUICK_CHECKS = [
    ("ruff check", ["run", "ruff", "check", "."]),
    ("ruff format", ["run", "ruff", "format", "--check", "."]),
    ("mypy", ["run", "mypy"]),
    ("pytest (dev Python)", ["run", "pytest"]),
]
# --isolated keeps .venv on the dev Python; the second run is the oldest runtime the module supports
COMPATIBILITY_CHECKS = [
    ("pytest (Python 3.9)", ["run", "--isolated", "--python", "3.9", "pytest"]),
    (
        "pytest (Python 3.9, pandas 1.3.5)",
        [
            "run",
            "--isolated",
            "--no-project",
            "--python",
            "3.9",
            "--with",
            "pandas==1.3.5",
            "--with",
            "numpy<1.22",
            "--with",
            "openpyxl==3.0.10",
            "--with",
            "packaging",
            "--with",
            "pytest",
            "pytest",
        ],
    ),
]


def run_check(uv_path: str, label: str, uv_arguments: list[str]) -> bool:
    """Run one check through uv, print its outcome, and return True when it passed."""
    print(f"== {label}", flush=True)
    started = time.monotonic()
    # Fixed commands from this file, no user input
    result = subprocess.run([uv_path, *uv_arguments], check=False)  # noqa: S603
    elapsed = time.monotonic() - started
    outcome = "ok" if result.returncode == 0 else f"FAILED (exit {result.returncode})"
    print(f"== {label}: {outcome} in {elapsed:.0f}s", flush=True)
    return result.returncode == 0


def main() -> int:
    """Run the checks, all of them even after a failure, and list the failed ones at the end.

    Returns:
        The process exit code: 0 when every check passed, 1 otherwise, 2 when uv is not installed.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quick", action="store_true", help="skip the Python 3.9 and pandas 1.3.5 test runs")
    arguments = parser.parse_args()

    uv_path = shutil.which("uv")
    if uv_path is None:
        print("uv is not on PATH: install it from https://docs.astral.sh/uv/", file=sys.stderr)
        return 2

    checks = list(QUICK_CHECKS)
    if not arguments.quick:
        checks.extend(COMPATIBILITY_CHECKS)

    failed_labels = []
    for label, uv_arguments in checks:
        if not run_check(uv_path, label, uv_arguments):
            failed_labels.append(label)

    if failed_labels:
        print(f"Failed: {', '.join(failed_labels)}", file=sys.stderr)
        return 1
    print(f"All {len(checks)} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
