"""The node URL and API key of the workstation tools, DKU_DSS_URL and DKU_API_KEY, from a single source.

The first source that sets either name gives both, so a key is never sent to another source's node:

1. the file given with --env-file, such as one file per node: .env.design-dev
2. the process environment
3. the file .env at the repository root

A settings file has one NAME=value per line, spaces around = and quotes around the value allowed; blank lines and
lines starting with # are skipped. .gitignore lists .env and .env.*: keep keys in those files only.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

SETTING_NAMES = ("DKU_DSS_URL", "DKU_API_KEY")
DEFAULT_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class SettingsError(Exception):
    """The node URL or API key is missing, or a settings file cannot be read."""


def add_env_file_argument(parser: argparse.ArgumentParser) -> None:
    """Add the --env-file option to a workstation tool's parser."""
    parser.add_argument(
        "--env-file",
        default=None,
        help="file with DKU_DSS_URL and DKU_API_KEY (NAME=value lines), used instead of the environment and .env",
    )


def parse_env_file(file_path: Path) -> dict[str, str]:
    """Return the NAME=value pairs of a settings file, quotes around the values removed.

    Raises:
        SettingsError: when the file cannot be read or a line is not NAME=value. The message gives the line number,
            never the line: it may hold a key.
    """
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as error:
        raise SettingsError(f"Cannot read the settings file {file_path}: {error}") from error
    values: dict[str, str] = {}
    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if not separator or not name.strip():
            raise SettingsError(f"{file_path}, line {line_number}: expected NAME=value")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name.strip()] = value
    return values


def read_node_settings(env_file: str | None) -> tuple[str, str]:
    """Return the node URL and API key from the first source that sets either (module docstring).

    Raises:
        SettingsError: when the chosen source lacks one of the two, or no source sets them.
    """
    if env_file is not None:
        source = f"the settings file {env_file}"
        settings = parse_env_file(Path(env_file))
    elif any(os.environ.get(name) for name in SETTING_NAMES):
        source = "the environment"
        settings = dict(os.environ)
    elif DEFAULT_ENV_FILE.is_file():
        source = f"the settings file {DEFAULT_ENV_FILE}"
        settings = parse_env_file(DEFAULT_ENV_FILE)
    else:
        raise SettingsError(
            "Set DKU_DSS_URL and DKU_API_KEY: in the environment, in .env, or in a file for --env-file."
        )

    missing_names = [name for name in SETTING_NAMES if not settings.get(name)]
    if missing_names:
        raise SettingsError(f"{' and '.join(missing_names)} missing from {source}.")
    return settings["DKU_DSS_URL"], settings["DKU_API_KEY"]
