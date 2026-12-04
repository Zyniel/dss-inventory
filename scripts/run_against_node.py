"""Run the inventory against a live DSS node from a workstation, and write the Excel + CSV report.

Development and validation tool only: in production the inventory runs inside DSS
(examples/dss/recipe_inventory.py).

    $env:DKU_DSS_URL = "https://<node>:<port>"      # PowerShell
    $env:DKU_API_KEY = "<admin or 'Manage all code envs' key>"
    uv run python scripts/run_against_node.py --node-label design-dev
    uv run python scripts/run_against_node.py --node-label design-dev --env cdp-std-py310-2026q4

Set REQUESTS_CA_BUNDLE if the node uses an internal certificate authority.
Output goes to ./output/<node-label>/ (git-ignored).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

import dataikuapi

# The project is not installed as a package: make src/ importable when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import dss_inventory as inv


def main() -> int:
    """Build the inventory of one node (or one env with --env) and write the Excel and CSV files.

    Returns:
        The process exit code: 0 on success, 1 when the node or the env cannot be read,
        2 when DKU_DSS_URL or DKU_API_KEY is missing.
    """
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--node-label", required=True, help="short node name, used in rows and in the output folder")
    parser.add_argument("--env", default=None, help="one code env name; all code envs when omitted")
    parser.add_argument("--lang", default="PYTHON", help="code env language for --env (PYTHON or R)")
    parser.add_argument("--name-pattern", default=None, help="regex filter on env names (all-envs mode)")
    parser.add_argument("--raw-desc", action="store_true", help="add raw_desc_json to codeenv_configs")
    parser.add_argument("--out-dir", default="output", help="output root directory")
    parser.add_argument("--csv-bom", action="store_true", help="start the CSV files with a UTF-8 BOM, for Excel")
    arguments = parser.parse_args()

    dss_url = os.environ.get("DKU_DSS_URL")
    api_key = os.environ.get("DKU_API_KEY")
    if not dss_url or not api_key:
        print("Set DKU_DSS_URL and DKU_API_KEY first.", file=sys.stderr)
        return 2

    client = dataikuapi.DSSClient(dss_url, api_key)
    # The library wraps DSS errors with the node, and the area or env, named (AreaReadError, CodeEnvReadError)
    try:
        if arguments.env:
            inventory = inv.codeenvs.read_one(
                client,
                arguments.env,
                env_lang=arguments.lang,
                node_label=arguments.node_label,
                include_raw_desc=arguments.raw_desc,
            )
        else:
            code_env_area = inv.CodeEnvs(name_pattern=arguments.name_pattern, include_raw_desc=arguments.raw_desc)
            inventory = inv.read_node(client, arguments.node_label, [inv.Node(), code_env_area])
    except (inv.AreaReadError, inv.CodeEnvReadError) as error:
        print(f"{error} ({dss_url})", file=sys.stderr)
        return 1

    output_dir = Path(arguments.out_dir) / arguments.node_label
    print(inv.write_excel(inventory, output_dir, file_name=f"dss_inventory_{arguments.node_label}.xlsx"))
    csv_paths = inv.write_csv_files(inventory, output_dir, prefix=arguments.node_label, include_bom=arguments.csv_bom)
    for written_path in csv_paths:
        print(written_path)

    print(inventory["codeenv_packages"]["status"].value_counts().to_string())
    errors = inventory["inventory_errors"]
    if not errors.empty:
        print(f"{len(errors)} errors, see the inventory_errors sheet", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
