"""Save the raw definition of code envs (get_settings().get_raw()) as JSON, to build real test fixtures.

The parsing in codeenv_inventory.py assumes some DSS payload shapes that were never checked on
a live node (Automation 'versions' / 'currentVersion' / 'noVersion', R and conda lists, user
permissions). Dump a few real definitions, check them, and turn them into tests.

    $env:DKU_DSS_URL = "https://<node>:<port>"
    $env:DKU_API_KEY = "<admin key>"
    uv run python scripts/dump_code_env_raw.py --node-label automation-dev --env my-env
    uv run python scripts/dump_code_env_raw.py --node-label automation-dev --all --limit 5

Files land in ./output/raw/<node-label>/<lang>__<env>.json (git-ignored). Review them before
copying into tests/fixtures/: they hold owner names, group names and package lists.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import dataikuapi

# The project is not installed as a package: make src/ importable when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import codeenv_inventory as cei


def dump_one(client: Any, env_lang: str, env_name: str, output_dir: Path) -> Path:
    """Write one raw definition and return the file path."""
    raw_env = client.get_code_env(env_lang, env_name).get_settings().get_raw()
    file_path = output_dir / f"{env_lang}__{env_name}.json"
    file_path.write_text(json.dumps(raw_env, indent=2, sort_keys=True), encoding="utf-8")
    return file_path


def main() -> int:
    """Dump one code env (--env) or every env of a language (--all) as JSON files.

    Returns:
        The process exit code: 0 on success, 1 when the node's env list or any env cannot be read,
        2 when the environment or the arguments are incomplete.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--node-label", required=True, help="short node name, used in the output folder")
    parser.add_argument("--env", default=None, help="one code env name")
    parser.add_argument("--lang", default="PYTHON", help="code env language (PYTHON or R)")
    parser.add_argument("--all", action="store_true", help="dump every env of the language")
    parser.add_argument("--limit", type=int, default=0, help="with --all: stop after N envs (0 = no limit)")
    parser.add_argument("--out-dir", default="output/raw", help="output root directory")
    arguments = parser.parse_args()

    dss_url = os.environ.get("DKU_DSS_URL")
    api_key = os.environ.get("DKU_API_KEY")
    if not dss_url or not api_key:
        print("Set DKU_DSS_URL and DKU_API_KEY first.", file=sys.stderr)
        return 2
    if not arguments.env and not arguments.all:
        print("Give --env <name> or --all.", file=sys.stderr)
        return 2

    client = dataikuapi.DSSClient(dss_url, api_key)
    output_dir = Path(arguments.out_dir) / arguments.node_label
    output_dir.mkdir(parents=True, exist_ok=True)

    if arguments.env:
        env_names = [arguments.env]
    else:
        try:
            summaries = cei.list_code_env_summaries(client, [arguments.lang], node_label=arguments.node_label)
        except cei.NodeReadError as error:
            print(f"{error} ({dss_url})", file=sys.stderr)
            return 1
        env_names = []
        for summary in summaries:
            env_names.append(summary.get("envName"))
        if arguments.limit:
            env_names = env_names[: arguments.limit]

    failed_count = 0
    for env_name in env_names:
        try:
            print(dump_one(client, arguments.lang, env_name, output_dir))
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
