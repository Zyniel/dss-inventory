"""Tables, rows and errors shared by the whole package: the five datasets and their columns.

Row builders return plain dicts (Row); InventoryRows collects them while a node is read; CodeEnvFrames turns them
into the DataFrames once, with the columns of DATASET_COLUMNS, also when a table is empty.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

# One output row: its keys are dataset columns.
Row = dict[str, Any]
# Raw JSON from the DSS API: a code env definition, an entry of the env list, a permission.
Payload = dict[str, Any]


DEFAULT_NODE_LABEL = "local"


# Columns of each DataFrame, in output order. Row builders produce exactly these keys
# (configs adds raw_desc_json at the end when include_raw_desc=True).
# The last columns of configs come from the env's build logs, not its definition (set by read_build_columns).
BUILD_COLUMNS = [
    "last_build_date",
    "last_build_by",
    "last_build_outcome",
    "last_rebuild_date",
    "spec_changed_since_build",
]
PACKAGE_COLUMNS = [
    "node",
    "env_lang",
    "env_name",
    "version_id",
    "deployment_mode",
    "python_interpreter",
    "core_packages_set",
    "package",
    "package_name",
    "is_requested",
    "requested_spec",
    "requested_specifier",
    "requested_pinned_version",
    "is_installed",
    "installed_version",
    "install_source",
    "status",
]
CONFIG_COLUMNS = [
    "node",
    "env_lang",
    "env_name",
    "version_id",
    "deployment_mode",
    "python_interpreter",
    "install_core_packages",
    "core_packages_set",
    "install_jupyter_support",
    "conda",
    "env_owner",
    "usable_by_all",
    "permissions_summary",
    "all_container_confs",
    "container_confs",
    "requested_count",
    "requested_options",
    "installed_count",
    "conda_spec_count",
    "created_date",
    "created_by",
    *BUILD_COLUMNS,
]
PERMISSION_COLUMNS = [
    "node",
    "env_lang",
    "env_name",
    "deployment_mode",
    "env_owner",
    "usable_by_all",
    "grantee_type",
    "grantee",
    "can_use",
    "can_update",
    "can_manage_users",
]
NODE_COLUMNS = ["node", "default_python_env"]
ERROR_COLUMNS = ["node", "env_lang", "env_name", "error"]
DATASET_COLUMNS = {
    "packages": PACKAGE_COLUMNS,
    "configs": CONFIG_COLUMNS,
    "permissions": PERMISSION_COLUMNS,
    "nodes": NODE_COLUMNS,
    "errors": ERROR_COLUMNS,
}
# Columns holding naive UTC dates, typed datetime64[ns] even when every value is missing (NaT) or the frame is
# empty, so that DSS and Excel store them as dates.
DATE_COLUMNS = {"configs": ["created_date", "last_build_date", "last_rebuild_date"]}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class CodeEnvInventoryError(Exception):
    """Base class of every error this module raises."""


class NodeReadError(CodeEnvInventoryError):
    """The code env list of a node could not be read (node down, wrong API key, missing rights)."""


class CodeEnvReadError(CodeEnvInventoryError):
    """One code env could not be read (unknown env, missing rights) or its definition could not be parsed."""


class UnknownTableError(CodeEnvInventoryError, ValueError):
    """A table name that is not one of the datasets (packages, configs, permissions, nodes, errors)."""


class DestinationError(CodeEnvInventoryError, TypeError):
    """An output destination that is neither a local path (str or Path) nor a dataiku.Folder."""


def utc_timestamp(epoch_ms: Any) -> pd.Timestamp | None:
    """Naive UTC timestamp for a DSS time in epoch milliseconds; None when DSS gives none.

    Raises:
        TypeError: The value is not a number.
    """
    if epoch_ms is None:
        return None
    if isinstance(epoch_ms, bool) or not isinstance(epoch_ms, (int, float)):
        raise TypeError(f"Expected a time in epoch milliseconds, got {epoch_ms!r}")
    return pd.Timestamp(epoch_ms, unit="ms")


def describe_error(error: BaseException) -> str:
    """'<ExceptionType>: <message>', so a parser bug (KeyError...) can be told apart from a DSS error."""
    return f"{type(error).__name__}: {error}"


def error_row(node_label: str, env_lang: str | None, env_name: str | None, error: BaseException | str) -> Row:
    """One row of the errors DataFrame; env_lang and env_name are None when a whole node failed.

    An exception is written by describe_error, a message as it is.
    """
    if isinstance(error, BaseException):
        message = describe_error(error)
    else:
        message = error
    return {"node": node_label, "env_lang": env_lang, "env_name": env_name, "error": message[:500]}


def node_row(node_label: str, default_python_env: str | None) -> Row:
    """One row of the nodes DataFrame; default_python_env is None when it could not be read."""
    return {"node": node_label, "default_python_env": default_python_env}


@dataclass
class InventoryRows:
    """Row lists accumulated while reading code envs, turned into DataFrames at the end."""

    packages: list[Row] = field(default_factory=list)
    configs: list[Row] = field(default_factory=list)
    permissions: list[Row] = field(default_factory=list)
    nodes: list[Row] = field(default_factory=list)
    errors: list[Row] = field(default_factory=list)

    def add_rows(self, other: InventoryRows) -> None:
        """Append every row of another InventoryRows (one code env read on its own)."""
        self.packages.extend(other.packages)
        self.configs.extend(other.configs)
        self.permissions.extend(other.permissions)
        self.nodes.extend(other.nodes)
        self.errors.extend(other.errors)


def dataset_columns(table_name: str, column_names: Iterable[str]) -> list[str]:
    """Fixed columns of a dataset, followed by any extra column present (raw_desc_json)."""
    columns = list(DATASET_COLUMNS[table_name])
    for column in column_names:
        if column not in columns:
            columns.append(column)
    return columns


def rows_to_frame(table_name: str, rows: list[Row]) -> pd.DataFrame:
    """Row dicts to a DataFrame with the dataset's columns, in order, even when empty (no rows)."""
    # A dict keeps the keys in first-seen order without duplicates (an ordered set)
    row_keys: dict[str, None] = {}
    for row in rows:
        for key in row:
            row_keys[key] = None
    frame = pd.DataFrame(rows, columns=dataset_columns(table_name, row_keys))
    for column in DATE_COLUMNS.get(table_name, []):
        frame[column] = pd.to_datetime(frame[column]).astype("datetime64[ns]")
    return frame


@dataclass
class CodeEnvFrames:
    """The five inventory DataFrames. Columns are fixed by DATASET_COLUMNS, also when empty."""

    packages: pd.DataFrame = field(default_factory=lambda: rows_to_frame("packages", []))
    configs: pd.DataFrame = field(default_factory=lambda: rows_to_frame("configs", []))
    permissions: pd.DataFrame = field(default_factory=lambda: rows_to_frame("permissions", []))
    nodes: pd.DataFrame = field(default_factory=lambda: rows_to_frame("nodes", []))
    errors: pd.DataFrame = field(default_factory=lambda: rows_to_frame("errors", []))

    @classmethod
    def from_rows(cls, rows: InventoryRows) -> CodeEnvFrames:
        """Build the DataFrames from accumulated rows."""
        return cls(
            packages=rows_to_frame("packages", rows.packages),
            configs=rows_to_frame("configs", rows.configs),
            permissions=rows_to_frame("permissions", rows.permissions),
            nodes=rows_to_frame("nodes", rows.nodes),
            errors=rows_to_frame("errors", rows.errors),
        )

    @classmethod
    def concat(cls, frames_list: Iterable[CodeEnvFrames]) -> CodeEnvFrames:
        """Merge several results (typically one per node) into one."""
        frames_list = list(frames_list)
        merged = {}
        for table_name in DATASET_COLUMNS:
            # Empty parts are left out: concatenating them raises a FutureWarning in pandas 2.x
            non_empty_parts = []
            for frames in frames_list:
                part = getattr(frames, table_name)
                if not part.empty:
                    non_empty_parts.append(part)
            if not non_empty_parts:
                merged[table_name] = rows_to_frame(table_name, [])
                continue
            combined = pd.concat(non_empty_parts, ignore_index=True)
            merged[table_name] = combined[dataset_columns(table_name, combined.columns)]
        return cls(**merged)

    def as_dict(self) -> dict[str, pd.DataFrame]:
        """DataFrames by dataset name: packages, configs, permissions, nodes, errors."""
        return {table_name: getattr(self, table_name) for table_name in DATASET_COLUMNS}


def error_frames(node_label: str, error: BaseException | str) -> CodeEnvFrames:
    """Result of a node that could not be read: its nodes row (default env unknown) and one node-level error.

    Keeps a failing node visible in the merge.
    """
    rows = InventoryRows(nodes=[node_row(node_label, None)], errors=[error_row(node_label, None, None, error)])
    return CodeEnvFrames.from_rows(rows)
