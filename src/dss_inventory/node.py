"""The node area: the node's own row in inventory_nodes, with its type and default Python env (admin rights needed)."""

from __future__ import annotations

from typing import Protocol

import pandas as pd

from dss_inventory.inventory import NODES_TABLE, AreaReadError, Inventory, Settings, Table, describe_error

AREA_NAME = "node"

# default_python_env of a node with no default set: its projects get the built-in env, not a code env.
BUILTIN_ENV = "BUILTIN"


class InstanceInfo(Protocol):
    """What DSSClient.get_instance_info() returns."""

    @property
    def node_type(self) -> str:
        """DESIGN, AUTOMATION or DEPLOYER."""
        ...


class NodeClient(Protocol):
    """The calls the node area makes on a DSS client."""

    def get_instance_info(self) -> InstanceInfo:
        """Global information about the node, its type among them."""
        ...

    def get_general_settings(self) -> Settings:
        """The node's general settings (admin rights needed)."""
        ...


def read_node_type(client: NodeClient) -> str:
    """The node type DSS reports: DESIGN, AUTOMATION or DEPLOYER.

    Raises whatever the DSS client raises, and TypeError on an unexpected value: the caller decides the failure scope.
    """
    node_type = client.get_instance_info().node_type
    if not isinstance(node_type, str) or not node_type:
        raise TypeError(f"nodeType should be a node type such as DESIGN, got {node_type!r}")
    return node_type


def read_default_python_env(client: NodeClient) -> str:
    """The node default env for Python: a code env name, or BUILTIN_ENV when the node sets none.

    Reads the node's general settings, which needs an API key with admin rights. Raises whatever the DSS client
    raises, and TypeError on an unexpected value: the caller decides the failure scope.
    """
    general_settings = client.get_general_settings().get_raw()
    code_env_settings = general_settings.get("codeEnvs") or {}
    env_name = code_env_settings.get("defaultPythonEnv")
    if not env_name:
        return BUILTIN_ENV
    if not isinstance(env_name, str):
        raise TypeError(f"codeEnvs.defaultPythonEnv should be a code env name, got {env_name!r}")
    return env_name


class Node:
    """The node area: one row per node in inventory_nodes."""

    name = AREA_NAME
    tables: tuple[Table, ...] = (NODES_TABLE,)

    def read(self, client: NodeClient, node_label: str) -> Inventory:
        """The node's row in inventory_nodes: its type and its default Python env.

        Raises:
            AreaReadError: A call is refused (node down, wrong API key, no admin rights for the general settings) or
                answers with an unexpected value.
        """
        try:
            node_type = read_node_type(client)
        except Exception as error:  # any failure to read the instance info means the area cannot be read
            raise AreaReadError(
                f"Node '{node_label}', area {AREA_NAME}: cannot read the instance info ({describe_error(error)})"
            ) from error
        try:
            default_python_env = read_default_python_env(client)
        except Exception as error:  # any failure to read the general settings means the area cannot be read
            raise AreaReadError(
                f"Node '{node_label}', area {AREA_NAME}: cannot read the node default env (general settings, admin "
                f"rights needed): {describe_error(error)}"
            ) from error
        node_row = {"node": node_label, "node_type": node_type, "default_python_env": default_python_env}
        return Inventory.from_rows({NODES_TABLE: [node_row]}, [self])

    def views(self, inventory: Inventory) -> dict[str, pd.DataFrame]:
        """The node area adds no view to a report."""
        return {}
