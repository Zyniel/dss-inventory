"""The inventory of a node: named tables with fixed columns, the tables every area shares, and the errors.

An area (dss_inventory.node.Node, dss_inventory.codeenvs.CodeEnvs) reads one part of a node and returns an Inventory
of its tables. read_node reads several areas of one node; Inventory.concat merges areas and nodes. Every table keeps
its columns, also when it has no rows, so a DSS dataset or a CSV file written from it keeps its schema.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import pandas as pd

# One output row: its keys are the columns of a table.
Row = dict[str, Any]
# Raw JSON from the DSS API: a code env definition, an entry of the env list, a permission.
Payload = dict[str, Any]

DEFAULT_NODE_LABEL = "local"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class InventoryError(Exception):
    """Base class of every error this package raises."""


class AreaReadError(InventoryError):
    """An area of a node could not be read: its listing or a node call failed (node down, wrong key, missing rights)."""


class UnknownTableError(InventoryError, ValueError):
    """A table name that is not one of the inventory's tables."""


class DestinationError(InventoryError, TypeError):
    """An output destination that is neither a local path (str or Path) nor a dataiku.Folder."""


def describe_error(error: BaseException) -> str:
    """'<ExceptionType>: <message>', so a parser bug (KeyError...) can be told apart from a DSS error."""
    return f"{type(error).__name__}: {error}"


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


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Table:
    """A table of the inventory: its name (also the name of the dataset it is written to by default) and columns.

    Attributes:
        name: Table name, prefixed by its area ('codeenv_packages'), or 'inventory_' for a table every area shares.
        columns: The columns, in output order. Row builders produce exactly these keys, plus optional extra columns
            that come last (raw_desc_json).
        date_columns: Columns holding naive UTC dates, typed datetime64[ns] even when every value is missing (NaT) or
            the table is empty, so that DSS and Excel store them as dates.
    """

    name: str
    columns: tuple[str, ...]
    date_columns: tuple[str, ...] = ()

    def ordered_columns(self, column_names: Iterable[str]) -> list[str]:
        """The table's columns, followed by any extra column present (raw_desc_json)."""
        columns = list(self.columns)
        for column in column_names:
            if column not in columns:
                columns.append(column)
        return columns

    def frame(self, rows: Sequence[Row]) -> pd.DataFrame:
        """Row dicts to a DataFrame with the table's columns, in order, even when there is no row."""
        # A dict keeps the keys in first-seen order without duplicates (an ordered set)
        row_keys: dict[str, None] = {}
        for row in rows:
            for key in row:
                row_keys[key] = None
        frame = pd.DataFrame(list(rows), columns=self.ordered_columns(row_keys))
        for column in self.date_columns:
            frame[column] = pd.to_datetime(frame[column]).astype("datetime64[ns]")
        return frame


# One row per node: its type (DESIGN, AUTOMATION or DEPLOYER) and the node default env for Python, the code env its
# projects get when they choose none.
NODES_TABLE = Table("inventory_nodes", ("node", "node_type", "default_python_env"))
# One row per object (a code env), or per area of a node, that could not be read. object is empty for an area.
ERRORS_TABLE = Table("inventory_errors", ("node", "area", "object", "error"))


def error_row(node_label: str, area: str, object_name: str | None, error: BaseException | str) -> Row:
    """One row of inventory_errors; object_name is None when a whole area failed.

    An exception is written by describe_error, a message as it is.
    """
    if isinstance(error, BaseException):
        message = describe_error(error)
    else:
        message = error
    return {"node": node_label, "area": area, "object": object_name, "error": message[:500]}


# ---------------------------------------------------------------------------
# Areas and the inventory
# ---------------------------------------------------------------------------


class Settings(Protocol):
    """A DSS settings handle: get_settings() of a code env, get_general_settings() of a node."""

    def get_raw(self) -> Payload:
        """The settings as DSS returns them."""
        ...


class Area(Protocol):
    """One part of a node the inventory reads: its tables, how to read them, and the views it adds to a report."""

    name: str
    tables: tuple[Table, ...]

    def read(self, client: Any, node_label: str) -> Inventory:
        """Read this area of the node behind the client: its tables and the errors table.

        Raises:
            AreaReadError: The area cannot be read (its listing or a node call failed).
        """
        ...

    def views(self, inventory: Inventory) -> dict[str, pd.DataFrame]:
        """Views built from this area's tables in the inventory, by name, for a report."""
        ...


class Inventory:
    """Tables by name, each with its fixed columns, and the areas that filled them. The errors table is always there.

    Build one with read_node, an area's read(), concat() or from_error(); read a table with inventory["table name"].
    """

    def __init__(self, frames: Mapping[Table, pd.DataFrame], areas: Sequence[Area] = ()) -> None:
        """Hold these tables, the errors table last (empty when frames has none), and the areas that filled them."""
        self._tables: dict[str, Table] = {}
        self._frames: dict[str, pd.DataFrame] = {}
        for table, frame in frames.items():
            if table != ERRORS_TABLE:
                self._tables[table.name] = table
                self._frames[table.name] = frame
        self._tables[ERRORS_TABLE.name] = ERRORS_TABLE
        self._frames[ERRORS_TABLE.name] = frames.get(ERRORS_TABLE, ERRORS_TABLE.frame([]))
        self._areas = tuple(areas)

    @classmethod
    def from_rows(cls, rows: Mapping[Table, Sequence[Row]], areas: Sequence[Area] = ()) -> Inventory:
        """Build the tables from row dicts, once, at the end of a read."""
        frames = {}
        for table, table_rows in rows.items():
            frames[table] = table.frame(table_rows)
        return cls(frames, areas)

    @classmethod
    def from_error(cls, node_label: str, area: Area, error: BaseException | str) -> Inventory:
        """What a caller records for an area it could not read: the area's tables, empty, and one error row.

        When the area fills inventory_nodes, the node keeps its row there with the label only, so a node that could not
        be read stays visible in a merge.
        """
        rows: dict[Table, list[Row]] = {}
        for table in area.tables:
            rows[table] = []
        if NODES_TABLE in rows:
            node_row: Row = dict.fromkeys(NODES_TABLE.columns)
            node_row["node"] = node_label
            rows[NODES_TABLE] = [node_row]
        rows[ERRORS_TABLE] = [error_row(node_label, area.name, None, error)]
        return cls.from_rows(rows, [area])

    @classmethod
    def concat(cls, inventories: Iterable[Inventory]) -> Inventory:
        """Merge several inventories (areas of a node, or nodes): every table of any of them, rows in order."""
        inventories = list(inventories)
        tables: dict[str, Table] = {}
        areas: dict[str, Area] = {}
        for inventory in inventories:
            for table in inventory.tables:
                tables.setdefault(table.name, table)
            for area in inventory.areas:
                areas.setdefault(area.name, area)

        frames = {}
        for table_name, table in tables.items():
            # Empty parts are left out: concatenating them raises a FutureWarning in pandas 2.x
            non_empty_parts = []
            for inventory in inventories:
                if table_name in inventory.table_names and not inventory[table_name].empty:
                    non_empty_parts.append(inventory[table_name])
            if not non_empty_parts:
                frames[table] = table.frame([])
                continue
            combined = pd.concat(non_empty_parts, ignore_index=True)
            frames[table] = combined[table.ordered_columns(combined.columns)]
        return cls(frames, list(areas.values()))

    def __getitem__(self, table_name: str) -> pd.DataFrame:
        """The DataFrame of one table.

        Raises:
            UnknownTableError: The inventory has no table of that name.
        """
        if table_name not in self._frames:
            raise UnknownTableError(f"No table '{table_name}' in this inventory. Tables: {self.table_names}")
        return self._frames[table_name]

    @property
    def table_names(self) -> list[str]:
        """The names of the tables, in output order: the areas' tables, then inventory_errors."""
        return list(self._frames)

    @property
    def tables(self) -> list[Table]:
        """The tables, in output order."""
        return list(self._tables.values())

    @property
    def areas(self) -> tuple[Area, ...]:
        """The areas that filled the tables."""
        return self._areas

    def as_dict(self) -> dict[str, pd.DataFrame]:
        """DataFrames by table name, in output order."""
        return dict(self._frames)


def read_node(client: Any, node_label: str, areas: Sequence[Area]) -> Inventory:
    """Read these areas of the node behind the client, in order, and merge them into one inventory.

    client is dataiku.api_client() inside DSS, or dataikuapi.DSSClient(url, api_key) for another node. Progress is
    logged at INFO level on the package's loggers.

    Raises:
        AreaReadError: An area cannot be read; the areas after it are not read.
    """
    parts = []
    for area in areas:
        parts.append(area.read(client, node_label))
    return Inventory.concat(parts)
