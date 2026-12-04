"""The node's own row: its default Python env, read from the general settings (admin rights needed)."""

from __future__ import annotations

from typing import Any

from dss_inventory.inventory import InventoryRows, describe_error, error_row, node_row

# default_python_env of a node with no default set: its projects get the built-in env, not a code env.
BUILTIN_ENV = "BUILTIN"


def read_default_python_env(client: Any) -> str:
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


def read_node_rows(client: Any, node_label: str) -> InventoryRows:
    """The node's own rows: its nodes row, plus one node-level error row when its default env cannot be read.

    An unreadable node default env (no admin rights, unexpected settings) leaves default_python_env empty.
    """
    rows = InventoryRows()
    try:
        default_python_env = read_default_python_env(client)
    except Exception as error:  # noqa: BLE001 - an unreadable node default env is an error row (ADR 0001)
        message = "Cannot read the node default env (general settings, admin rights needed): " + describe_error(error)
        rows.nodes.append(node_row(node_label, None))
        rows.errors.append(error_row(node_label, None, None, message))
        return rows
    rows.nodes.append(node_row(node_label, default_python_env))
    return rows
