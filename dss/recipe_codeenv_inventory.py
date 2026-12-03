"""DSS Python recipe: code env inventory of one or several DSS nodes.

Setup
    1. Put codeenv_inventory.py in the project library (Libraries > lib/python/).
    2. Create a Python recipe with no input and 4 dataset outputs:
       codeenv_packages, codeenv_configs, codeenv_permissions, codeenv_errors.
    3. Run it as a user (or a scenario "Run as" user) who is admin or has
       "Manage all code envs" on every node listed below.
    4. For remote nodes, store each node's API key as a user secret
       (Profile > Credentials > Other credentials) under the name given in NODES.
    5. Optional: add a managed folder output and set REPORT_FOLDER to its name or id
       to also get an Excel workbook and CSV files, one sub-folder per run date.

codeenv_packages: one row per node x code env (x version) x package, with requested_spec,
installed_version and status. Pivot it with a Pivot recipe
(rows: package, columns: env_name, value: installed_version).
codeenv_permissions: one row per code env x grantee (owner, everyone, group, user)
with can_use / can_update / can_manage_users.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import dataiku
import dataikuapi

import codeenv_inventory as cei

# label, URL (None = the node this recipe runs on), user secret holding the API key
NODES = [
    ("design-dev", None, None),
    # ("automation-dev", "https://automation-dev.example:11200", "DSS_KEY_AUTOMATION_DEV"),
    # ("design-prod", "https://design-prod.example:11200", "DSS_KEY_DESIGN_PROD"),
]

LANGUAGES = ["PYTHON"]  # add "R" to include R code envs

OUTPUT_DATASETS = {
    "packages": "codeenv_packages",
    "configs": "codeenv_configs",
    "permissions": "codeenv_permissions",
    "errors": "codeenv_errors",
}

REPORT_FOLDER = None  # e.g. "codeenv_reports": managed folder output for the Excel + CSV snapshot


def read_user_secrets() -> dict[str, str]:
    """User secrets of the user running the recipe, as {name: value}."""
    auth_info = dataiku.api_client().get_auth_info(with_secrets=True)
    secrets: dict[str, str] = {}
    for secret in auth_info.get("secrets", []):
        secrets[secret["key"]] = secret["value"]
    return secrets


def client_for(node_url: str | None, secret_name: str | None, secrets: dict[str, str]) -> Any:
    """Client for the node this recipe runs on (node_url None), or for a remote node."""
    if node_url is None:
        return dataiku.api_client()
    if secret_name not in secrets:
        raise KeyError(f"User secret '{secret_name}' not found (API key for {node_url})")
    return dataikuapi.DSSClient(node_url, secrets[secret_name])


secrets = read_user_secrets() if any(node_url for _, node_url, _ in NODES) else {}

node_results = []
for node_label, node_url, secret_name in NODES:
    try:
        client = client_for(node_url, secret_name, secrets)
        node_results.append(cei.get_all_code_env_frames(client, node_label=node_label, languages=LANGUAGES))
    except Exception as error:  # noqa: BLE001 - a node that is down must not hide the others (too broad: ADR 0001)
        node_results.append(cei.error_frames(node_label, error))

frames = cei.CodeEnvFrames.concat(node_results)
cei.write_dss_datasets(frames, OUTPUT_DATASETS)

if REPORT_FOLDER:
    report_folder = dataiku.Folder(REPORT_FOLDER)
    run_date = date.today().isoformat()
    print(cei.write_excel(frames, report_folder, sub_path=run_date))
    for written_path in cei.write_csv_files(frames, report_folder, sub_path=run_date):
        print(written_path)

print(frames.packages["status"].value_counts())
