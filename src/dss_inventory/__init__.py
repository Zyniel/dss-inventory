"""Inventory of Dataiku DSS nodes, area by area, as pandas DataFrames with fixed columns.

An area is one part of a node the inventory reads: Node (the node's own row) and CodeEnvs (code envs: requested and
installed packages, configuration, permissions, builds). Read-only.

    import dataiku
    import dss_inventory as inv

    client = dataiku.api_client()
    inventory = inv.read_node(client, "design-prod", [inv.Node(), inv.CodeEnvs(languages=["PYTHON"])])
    inventory["codeenv_packages"]        # one row per code env x package, with a status
    inventory["inventory_errors"]        # what could not be read

    inv.codeenvs.read_one(client, "cdp-std-py310-2026q4")   # one code env
    inv.codeenvs.find_package(inventory["codeenv_packages"], "pandas")

To read another node, pass dataikuapi.DSSClient(url, api_key) instead of dataiku.api_client(), and merge several
nodes with Inventory.concat([...]).

The tables (columns fixed by each Table, kept even when empty):

    codeenv_packages     one row per code env (x version) x package: requested_spec, installed_version, status
    codeenv_configs      one row per code env (x version): settings, creation and latest build
    codeenv_permissions  one row per code env x grantee (owner, everyone, group, user)
    inventory_nodes      one row per node: node_type (DESIGN, AUTOMATION, DEPLOYER) and default_python_env, the
                         code env its projects get when they choose none, BUILTIN for DSS's built-in env
    inventory_errors     one row per code env, or per area of a node, that could not be read: node, area, object

Failures (ADR 0001): an env that cannot be read or parsed is an error row and its area goes on. An area whose listing,
or one of the node's calls, fails raises AreaReadError, and read_node reads no area after it: the caller decides what
it means, and can record it with Inventory.from_error(node_label, area, error).

Outputs: write_dss_datasets(), write_csv_files(), write_excel(), the last two to a local directory or a
dataiku.Folder, with the views of each area (codeenv_matrix, codeenv_version_spread, codeenv_requested_issues).
CSV files are UTF-8 without a BOM unless include_bom=True.

Tested against dataiku-api-client 13.2.4 and pandas 1.3.5 to 2.2. The caller needs "Manage all code envs" (or admin)
to read every env, and admin for the node area (it reads the general settings; otherwise AreaReadError).
"""

from __future__ import annotations

from dss_inventory import codeenvs
from dss_inventory.codeenvs import CodeEnvReadError, CodeEnvs
from dss_inventory.inventory import (
    ERRORS_TABLE,
    NODES_TABLE,
    Area,
    AreaReadError,
    DestinationError,
    Inventory,
    InventoryError,
    Table,
    UnknownTableError,
    read_node,
)
from dss_inventory.node import BUILTIN_ENV, Node
from dss_inventory.outputs import write_csv_files, write_dss_datasets, write_excel

__all__ = [
    "BUILTIN_ENV",
    "ERRORS_TABLE",
    "NODES_TABLE",
    "Area",
    "AreaReadError",
    "CodeEnvReadError",
    "CodeEnvs",
    "DestinationError",
    "Inventory",
    "InventoryError",
    "Node",
    "Table",
    "UnknownTableError",
    "codeenvs",
    "read_node",
    "write_csv_files",
    "write_dss_datasets",
    "write_excel",
]
