"""DSS Python recipe: code env inventory of one or several DSS nodes.

Setup
    1. Put codeenv_inventory.py in the project library (Libraries > lib/python/).
    2. Create a Python recipe with no input and 4 dataset outputs:
       codeenv_packages, codeenv_configs, codeenv_permissions, codeenv_errors.
    3. List the nodes to read in the project variable codeenv_inventory_nodes
       (Project > ... > Variables), url null for the node running this recipe:
       {"codeenv_inventory_nodes": [
           {"label": "design-dev", "url": null, "secret": null},
           {"label": "automation-dev", "url": "https://automation-dev:11200", "secret": "DSS_KEY_AUTOMATION_DEV"}
       ]}
    4. For remote nodes, store each node's API key as a user secret
       (Profile > Credentials > Other credentials) under the name given in "secret".
    5. Run it as a user (or a scenario "Run as" user) who is admin or has
       "Manage all code envs" on every listed node.
    6. Optional: add a managed folder output and set REPORT_FOLDER to its name or id
       to also get an Excel workbook and CSV files, one sub-folder per run date.

Failures (docs/adr/0001): a node that cannot be read, or a code env that cannot be read or parsed,
becomes a row in codeenv_errors and the job goes on. A missing or invalid node list, or a missing
user secret, fails the job before anything is read.

codeenv_packages: one row per node x code env (x version) x package, with requested_spec,
installed_version and status. Pivot it with a Pivot recipe
(rows: package, columns: env_name, value: installed_version).
codeenv_permissions: one row per code env x grantee (owner, everyone, group, user)
with can_use / can_update / can_manage_users.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

import dataiku
import dataikuapi

import codeenv_inventory as cei

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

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


def client_for(node: cei.NodeSpec, secrets: dict[str, str]) -> Any:
    """Client for the node running this recipe (url None), or for a remote node with its key from the secrets."""
    if node.url is None:
        return dataiku.api_client()
    if node.secret not in secrets:
        raise KeyError(f"User secret '{node.secret}' not found (API key of node '{node.label}', {node.url})")
    return dataikuapi.DSSClient(node.url, secrets[node.secret])


# Setup: node list and one client per node. Any error here fails the job.
nodes = cei.read_node_list(dataiku.api_client().get_default_project().get_variables())
needs_secrets = False
for node in nodes:
    if node.url:
        needs_secrets = True
secrets = read_user_secrets() if needs_secrets else {}
clients = []
for node in nodes:
    clients.append(client_for(node, secrets))

# Inventory: a node that cannot be read becomes an error row and does not hide the others.
node_results = []
for node, client in zip(nodes, clients):
    try:
        node_results.append(cei.get_all_code_env_frames(client, node_label=node.label, languages=LANGUAGES))
    except cei.NodeReadError as error:
        logger.warning("%s", error)
        node_results.append(cei.error_frames(node.label, error))

frames = cei.CodeEnvFrames.concat(node_results)
cei.write_dss_datasets(frames, OUTPUT_DATASETS)

if REPORT_FOLDER:
    report_folder = dataiku.Folder(REPORT_FOLDER)
    run_date = date.today().isoformat()
    print(cei.write_excel(frames, report_folder, sub_path=run_date))
    for written_path in cei.write_csv_files(frames, report_folder, sub_path=run_date):
        print(written_path)

print(frames.packages["status"].value_counts())
