"""Save what DSS returns about code envs as JSON, to build real test fixtures.

The parsing in dss_inventory assumes some DSS payload shapes that were never checked on
a live node (Automation 'versions' / 'currentVersion' / 'noVersion', R lists, user
permissions). Dump a few real definitions, check them, and turn them into tests.

    uv run python scripts/dump_code_env_raw.py --node-label automation-dev --env my-env --env-file .env.automation-dev
    uv run python scripts/dump_code_env_raw.py --node-label automation-dev --all --limit 5

The node URL and an admin key come from DKU_DSS_URL and DKU_API_KEY: in the file given with --env-file, else the
environment, else .env (scripts/node_settings.py).

Files land in ./output/raw/<node-label>/ (git-ignored):
    <lang>__code_envs.json     the node's env list entries for the language (list_code_envs())
    <lang>__<env>.json         one env's raw definition (get_settings().get_raw())
    <lang>__<env>.logs.json    one env's log list (list_logs(): log names, sizes, last write times)
Review them before copying into tests/fixtures/: they hold owner names, group names and package lists.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

import dataikuapi

# The project is not installed as a package: make src/ importable when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import dss_inventory as inv
from dss_inventory.codeenvs import list_code_env_summaries
from node_settings import SettingsError, add_env_file_argument, read_node_settings


def write_json(file_path: Path, payload: Any) -> Path:
    """Write a DSS payload as indented JSON with sorted keys and return the file path."""
    file_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return file_path


def dump_one(client: Any, env_lang: str, env_name: str, output_dir: Path) -> list[Path]:
    """Write one env's raw definition, then its log list, and return the file paths."""
    code_env = client.get_code_env(env_lang, env_name)
    definition_path = write_json(output_dir / f"{env_lang}__{env_name}.json", code_env.get_settings().get_raw())
    logs_path = write_json(output_dir / f"{env_lang}__{env_name}.logs.json", code_env.list_logs())
    return [definition_path, logs_path]


def main() -> int:
    """Dump one code env (--env) or every env of a language (--all) as JSON files.

    Returns:
        The process exit code: 0 on success, 1 when the node's env list or any env cannot be read,
        2 when the node URL, the API key or the arguments are missing.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--node-label", required=True, help="short node name, used in the output folder")
    parser.add_argument("--env", default=None, help="one code env name")
    parser.add_argument("--lang", default="PYTHON", help="code env language (PYTHON or R)")
    parser.add_argument("--all", action="store_true", help="dump every env of the language")
    parser.add_argument("--limit", type=int, default=0, help="with --all: stop after N envs (0 = no limit)")
    parser.add_argument("--out-dir", default="output/raw", help="output root directory")
    add_env_file_argument(parser)
    arguments = parser.parse_args()

    try:
        dss_url, api_key = read_node_settings(arguments.env_file)
    except SettingsError as error:
        print(error, file=sys.stderr)
        return 2
    if not arguments.env and not arguments.all:
        print("Give --env <name> or --all.", file=sys.stderr)
        return 2

    client = dataikuapi.DSSClient(dss_url, api_key)
    output_dir = Path(arguments.out_dir) / arguments.node_label
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        summaries = list_code_env_summaries(client, [arguments.lang], node_label=arguments.node_label)
    except inv.AreaReadError as error:
        print(f"{error} ({dss_url})", file=sys.stderr)
        return 1
    print(write_json(output_dir / f"{arguments.lang}__code_envs.json", summaries))

    if arguments.env:
        env_names = [arguments.env]
    else:
        env_names = []
        for summary in summaries:
            env_names.append(summary.get("envName"))
        if arguments.limit:
            env_names = env_names[: arguments.limit]

    failed_count = 0
    for env_name in env_names:
        try:
            for file_path in dump_one(client, arguments.lang, env_name, output_dir):
                print(file_path)
        except Exception as error:  # noqa: BLE001 - keep dumping the others, report the failure below
            failed_count += 1
            print(
                f"Node '{arguments.node_label}' ({dss_url}), {arguments.lang} code env '{env_name}': "
                f"{type(error).__name__}: {error}",
                file=sys.stderr,
            )
    if failed_count:
        print(f"{failed_count} of {len(env_names)} code envs could not be dumped", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
