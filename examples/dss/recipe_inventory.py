"""Example DSS Python recipe: inventory of one or several DSS nodes, each node and its code envs.

An example of use of dss_inventory, not part of it: adapt the areas, datasets and report folder as needed.

Setup
    1. Copy the folder src/dss_inventory/ into the project library (Libraries > lib/python/dss_inventory/).
    2. Create a Python recipe with no input and 5 dataset outputs:
       codeenv_packages, codeenv_configs, codeenv_permissions, inventory_nodes, inventory_errors.
       Run it in the built-in env or a code env with packaging (Jupyter support installs it).
    3. List the nodes to read in the project variable inventory_nodes
       (Project > ... > Variables), url null for the node running this recipe:
       see NODE_LIST_EXAMPLE below.
    4. For remote nodes, store each node's API key as a user secret
       (Profile > Credentials > Other credentials) under the name given in "secret".
    5. Run it as a user (or a scenario "Run as" user) who is admin or has
       "Manage all code envs" on every listed node. Without admin rights the node area of each node
       fails (a row in inventory_errors, the node's row in inventory_nodes with its label only),
       and its code envs are still read.
    6. Optional: add a managed folder output and set REPORT_FOLDER to its name or id
       to also get an Excel workbook and CSV files, one sub-folder per run date.
       The CSVs are UTF-8 without a BOM; set CSV_INCLUDE_BOM to True if people open them
       in Excel by double-click (or have them open the workbook instead).

Failures (docs/adr/0001): a code env that cannot be read or parsed is a row in inventory_errors, written by
dss_inventory. An area of a node that cannot be read (AreaReadError: node down, wrong API key, missing rights)
becomes a row in inventory_errors here, with Inventory.from_error, and the job goes on with the next area and
node. A missing or invalid node list, or a missing user secret, fails the job before anything is read.

The node list is read here, not in dss_inventory (docs/adr/0002): the library reads the node
behind the client it is given, and this recipe chooses the nodes and builds their clients.

codeenv_packages: one row per node x code env (x version) x package, with requested_spec,
installed_version and status. Pivot it with a Pivot recipe
(rows: package, columns: env_name, value: installed_version).
codeenv_permissions: one row per code env x grantee (owner, everyone, group, user)
with can_use / can_update / can_manage_users.
inventory_nodes: one row per listed node, with node_type (DESIGN, AUTOMATION, DEPLOYER) and default_python_env:
the code env its projects get when they choose none, BUILTIN for DSS's built-in env; both empty when the node area
could not be read.

Each table is written to the dataset of the same name; write_dss_datasets(inventory, {"codeenv_packages": "..."})
writes chosen tables to other datasets.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

import dataiku
import dataikuapi

import dss_inventory as inv

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

LANGUAGES = ["PYTHON"]  # add "R" to include R code envs

# The areas read on each node, in order: the node's own row, then its code envs
AREAS: list[inv.Area] = [inv.Node(), inv.CodeEnvs(languages=LANGUAGES)]

REPORT_FOLDER = None  # e.g. "codeenv_reports": managed folder output for the Excel + CSV snapshot
CSV_INCLUDE_BOM = False  # True if people open the CSVs in Excel by double-click (accents need a BOM there)


# ---------------------------------------------------------------------------
# Node list: which DSS nodes this recipe reads (project variable)
# ---------------------------------------------------------------------------

NODE_LIST_VARIABLE = "inventory_nodes"
NODE_KEYS = ("label", "url", "secret")  # the keys of one node entry
NODE_LIST_EXAMPLE = (
    '[{"label": "design-dev", "url": null, "secret": null}, '
    '{"label": "automation-dev", "url": "https://automation-dev:11200", "secret": "DSS_KEY_AUTOMATION_DEV"}]'
)


class NodeListError(ValueError):
    """The node list (project variable inventory_nodes) is missing or invalid."""


@dataclass(frozen=True)
class NodeSpec:
    """One DSS node to inventory.

    Attributes:
        label: Node label, shown in every row (node column).
        url: Base URL of a remote node; None for the local node (the one running this recipe).
        secret: Name of the user secret holding a remote node's API key.
    """

    label: str
    url: str | None = None
    secret: str | None = None

    @property
    def is_remote(self) -> bool:
        """True for a node reached through its URL with an API key, False for the node running this recipe."""
        return self.url is not None


def optional_text(entry: dict[str, Any], key: str, label: str) -> str | None:
    """entry[key] as a string, None when it is missing, null or empty; NodeListError for any other type."""
    value = entry.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise NodeListError(f"Node '{label}': \"{key}\" must be a string or null, got {value!r}")
    return value


def read_node_spec(entry: Any, position: int) -> NodeSpec:
    """One entry of the node list as a NodeSpec; NodeListError naming the entry when it is invalid.

    Strict on purpose: a misspelt key or a secret without a url would otherwise read the node running the
    recipe under a remote node's label, and the job would succeed.
    """
    if not isinstance(entry, dict):
        raise NodeListError(f"{NODE_LIST_VARIABLE}[{position}] must be an object, got {entry!r}")
    label = entry.get("label")
    if not isinstance(label, str) or not label:
        raise NodeListError(f'{NODE_LIST_VARIABLE}[{position}] needs a non-empty "label": {entry!r}')
    unknown_keys = sorted(set(entry) - set(NODE_KEYS))
    if unknown_keys:
        raise NodeListError(f"Node '{label}': unknown keys {unknown_keys}, expected {list(NODE_KEYS)}")

    url = optional_text(entry, "url", label)
    secret = optional_text(entry, "secret", label)
    if url is None and secret is not None:
        raise NodeListError(
            f'Node \'{label}\' has a "secret" but no "url": give its url, or null for both on the node running '
            "the recipe"
        )
    if url is not None and secret is None:
        raise NodeListError(f"Node '{label}' has a url but no \"secret\": name the user secret that holds its API key")
    if url is not None and not url.startswith(("http://", "https://")):
        raise NodeListError(f"Node '{label}': \"url\" must start with http:// or https://, got {url!r}")
    return NodeSpec(label=label, url=url, secret=secret)


def read_node_list(project_variables: dict[str, Any]) -> list[NodeSpec]:
    """Nodes listed in the project variable inventory_nodes.

    Args:
        project_variables: What DSSProject.get_variables() returns, {"standard": {...}, "local": {...}}.
            A local variable overrides a standard one of the same name.

    Raises:
        NodeListError: The variable is missing, is not a list, or has an invalid entry.
    """
    variables: dict[str, Any] = {}
    variables.update(project_variables.get("standard") or {})
    variables.update(project_variables.get("local") or {})
    if NODE_LIST_VARIABLE not in variables:
        raise NodeListError(f"Add the project variable {NODE_LIST_VARIABLE}, for example: {NODE_LIST_EXAMPLE}")

    entries = variables[NODE_LIST_VARIABLE]
    if not isinstance(entries, list) or not entries:
        raise NodeListError(f"{NODE_LIST_VARIABLE} must be a list of nodes, for example: {NODE_LIST_EXAMPLE}")
    nodes = []
    labels_seen = set()
    for position, entry in enumerate(entries):
        node = read_node_spec(entry, position)
        if node.label in labels_seen:
            raise NodeListError(f"Node '{node.label}' is listed twice in {NODE_LIST_VARIABLE}: labels must be unique")
        labels_seen.add(node.label)
        nodes.append(node)
    return nodes


# ---------------------------------------------------------------------------
# Clients: the node running this recipe, or a remote node with its API key
# ---------------------------------------------------------------------------


def read_user_secrets() -> dict[str, str]:
    """User secrets of the user running the recipe, as {name: value}."""
    auth_info = dataiku.api_client().get_auth_info(with_secrets=True)
    secrets: dict[str, str] = {}
    for secret in auth_info.get("secrets", []):
        secrets[secret["key"]] = secret["value"]
    return secrets


def client_for(node: NodeSpec, secrets: dict[str, str]) -> Any:
    """Client for the node running this recipe, or for a remote node with its API key from the secrets."""
    if not node.is_remote:
        return dataiku.api_client()
    if node.secret not in secrets:
        raise KeyError(f"User secret '{node.secret}' not found (API key of node '{node.label}', {node.url})")
    return dataikuapi.DSSClient(node.url, secrets[node.secret])


# ---------------------------------------------------------------------------
# Run
# ---------------------------------------------------------------------------

# Setup: node list and one client per node. Any error here fails the job.
nodes = read_node_list(dataiku.api_client().get_default_project().get_variables())
needs_secrets = False
for node in nodes:
    if node.is_remote:
        needs_secrets = True
secrets = read_user_secrets() if needs_secrets else {}
clients = []
for node in nodes:
    clients.append(client_for(node, secrets))

# Inventory: an area that cannot be read becomes an error row and hides neither the other areas nor the other nodes.
parts = []
for node, client in zip(nodes, clients):
    for area in AREAS:
        try:
            parts.append(area.read(client, node.label))
        except inv.AreaReadError as error:
            logger.warning("%s", error)
            parts.append(inv.Inventory.from_error(node.label, area, error))

inventory = inv.Inventory.concat(parts)
inv.write_dss_datasets(inventory)

if REPORT_FOLDER:
    report_folder = dataiku.Folder(REPORT_FOLDER)
    run_date = date.today().isoformat()
    print(inv.write_excel(inventory, report_folder, sub_path=run_date))
    for written_path in inv.write_csv_files(inventory, report_folder, sub_path=run_date, include_bom=CSV_INCLUDE_BOM):
        print(written_path)

print(inventory["codeenv_packages"]["status"].value_counts())
