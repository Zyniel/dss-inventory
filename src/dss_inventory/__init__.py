"""Inventory of Dataiku DSS nodes: code env configuration, requested and installed packages, permissions.

Everything comes out as pandas DataFrames, for one code env or for all code envs of a node.
Read-only: up to three GETs per code env (definition, log list, latest build log), plus the general settings once
per node for all code envs; no usage lookup.

    import dataiku
    import dss_inventory as inv

    client = dataiku.api_client()

    # One code env
    frames = inv.get_code_env_frames(client, "cdp-std-py310-2026q4")
    frames.packages

    # All code envs of the node
    frames = inv.get_all_code_env_frames(client, node_label="design-prod")
    frames.packages, frames.configs, frames.permissions, frames.nodes, frames.errors

To read another node, pass dataikuapi.DSSClient(url, api_key) instead of dataiku.api_client(),
and merge several nodes with CodeEnvFrames.concat([...]).

The five DataFrames (columns fixed by DATASET_COLUMNS, kept even when empty):

    packages     one row per code env x package: requested_spec next to installed_version, and a status
                 env_name  | package  | requested_spec  | installed_version | status
                 std-py310 | pandas   |                 | 2.2.3             | NOT_REQUESTED (core or dependency)
                 std-py310 | xlrd     | xlrd==2.0.2     | 2.0.2             | OK
                 legacy    | requests | requests==2.31  | 2.28.0            | OUT_OF_SPEC
                 legacy    | openpyxl | openpyxl        |                   | NOT_INSTALLED
    configs      one row per code env (per version on Automation nodes): interpreter, core package set,
                 Jupyter, owner, containers, one-line permissions summary; then creation (definition) and
                 latest build, outcome, rebuild and "spec changed since build" (build logs of Design-node
                 Python envs only), dates in naive UTC
    permissions  one row per code env x grantee (owner, everyone, group, user) with can_use / can_update /
                 can_manage_users
    nodes        one row per node (all code envs only): default_python_env, the code env its projects get
                 when they choose none, BUILTIN for DSS's built-in env, empty when it could not be read
    errors       code envs, or whole nodes, that could not be read

packages, configs, permissions and errors share the identity columns node, env_lang, env_name
(+ version_id where it applies); nodes has node only.

Optional views built from frames.packages: find_package(), package_matrix(), version_spread(),
requested_issues(). Outputs: write_dss_datasets(), write_csv_files(), write_excel(), the last two
to a local directory or a dataiku.Folder. CSV files are UTF-8 without a BOM unless include_bom=True.

Tested against dataiku-api-client 13.2.4 and pandas 2.2. The caller needs "Manage all code envs"
(or admin) to read every env, and admin to read the node default env (otherwise a row in errors).
"""

from __future__ import annotations

from dss_inventory.codeenvs import get_all_code_env_frames, get_code_env_frames
from dss_inventory.codeenvs.build_logs import BUILD_OUTCOME_FAILED, BUILD_OUTCOME_SUCCESS
from dss_inventory.codeenvs.rows import (
    GRANTEE_EVERYONE,
    GRANTEE_GROUP,
    GRANTEE_OWNER,
    GRANTEE_USER,
    STATUS_NO_INSTALLED_LIST,
    STATUS_NOT_APPLICABLE,
    STATUS_NOT_INSTALLED,
    STATUS_NOT_REQUESTED,
    STATUS_OK,
    STATUS_OUT_OF_SPEC,
    STATUS_UNCHECKED,
)
from dss_inventory.codeenvs.views import find_package, package_matrix, requested_issues, version_spread
from dss_inventory.inventory import (
    CONFIG_COLUMNS,
    DATASET_COLUMNS,
    DEFAULT_NODE_LABEL,
    ERROR_COLUMNS,
    NODE_COLUMNS,
    PACKAGE_COLUMNS,
    PERMISSION_COLUMNS,
    CodeEnvFrames,
    CodeEnvInventoryError,
    CodeEnvReadError,
    DestinationError,
    NodeReadError,
    UnknownTableError,
    error_frames,
)
from dss_inventory.node import BUILTIN_ENV
from dss_inventory.outputs import write_csv_files, write_dss_datasets, write_excel

__all__ = [
    "BUILD_OUTCOME_FAILED",
    "BUILD_OUTCOME_SUCCESS",
    "BUILTIN_ENV",
    "CONFIG_COLUMNS",
    "DATASET_COLUMNS",
    "DEFAULT_NODE_LABEL",
    "ERROR_COLUMNS",
    "GRANTEE_EVERYONE",
    "GRANTEE_GROUP",
    "GRANTEE_OWNER",
    "GRANTEE_USER",
    "NODE_COLUMNS",
    "PACKAGE_COLUMNS",
    "PERMISSION_COLUMNS",
    "STATUS_NOT_APPLICABLE",
    "STATUS_NOT_INSTALLED",
    "STATUS_NOT_REQUESTED",
    "STATUS_NO_INSTALLED_LIST",
    "STATUS_OK",
    "STATUS_OUT_OF_SPEC",
    "STATUS_UNCHECKED",
    "CodeEnvFrames",
    "CodeEnvInventoryError",
    "CodeEnvReadError",
    "DestinationError",
    "NodeReadError",
    "UnknownTableError",
    "error_frames",
    "find_package",
    "get_all_code_env_frames",
    "get_code_env_frames",
    "package_matrix",
    "requested_issues",
    "version_spread",
    "write_csv_files",
    "write_dss_datasets",
    "write_excel",
]
