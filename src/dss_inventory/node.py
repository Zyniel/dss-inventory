"""The node area: the node's own row in inventory_nodes, with its default Python env (admin rights needed)."""

from __future__ import annotations

from typing import Protocol

import pandas as pd

from dss_inventory.inventory import (
    ERRORS_TABLE,
    NODES_TABLE,
    Inventory,
    Row,
    Settings,
    Table,
    describe_error,
    error_row,
)

# default_python_env of a node with no default set: its projects get the built-in env, not a code env.
BUILTIN_ENV = "BUILTIN"


class NodeClient(Protocol):
    """The calls the node area makes on a DSS client."""

    def get_general_settings(self) -> Settings:
        """The node's general settings (admin rights needed)."""
        ...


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

    name = "node"
    tables: tuple[Table, ...] = (NODES_TABLE,)

    def read(self, client: NodeClient, node_label: str) -> Inventory:
        """The node's row in inventory_nodes.

        An unreadable node default env (no admin rights, unexpected settings) leaves default_python_env empty and adds
        an error row.
        """
        errors: list[Row] = []
        default_python_env = None
        try:
            default_python_env = read_default_python_env(client)
        except Exception as error:  # noqa: BLE001 - an unreadable node default env is an error row (ADR 0001)
            message = "Cannot read the node default env (general settings, admin rights needed): " + describe_error(
                error
            )
            errors.append(error_row(node_label, self.name, None, message))
        node_row = {"node": node_label, "default_python_env": default_python_env}
        return Inventory.from_rows({NODES_TABLE: [node_row], ERRORS_TABLE: errors}, [self])

    def views(self, inventory: Inventory) -> dict[str, pd.DataFrame]:
        """The node area adds no view to a report."""
        return {}
