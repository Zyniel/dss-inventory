"""Outputs: DSS datasets, CSV and Excel files, written to a local directory or a managed folder."""

from __future__ import annotations

import io
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol, Union

import pandas as pd

from dss_inventory.inventory import DestinationError, Inventory, UnknownTableError


class Folder(Protocol):
    """A DSS managed folder (dataiku.Folder): files are written with upload_data, whatever the folder storage."""

    def upload_data(self, path: str, data: bytes) -> Any:
        """Write data to path in the folder."""
        ...


# A destination is either a local directory (str or Path) or a dataiku.Folder object.
Destination = Union[str, Path, Folder]


def report_tables(inventory: Inventory, include_views: bool = True) -> dict[str, pd.DataFrame]:
    """Every table of the inventory (always, even empty), then the views of its areas that are not empty."""
    tables = inventory.as_dict()
    if include_views:
        for area in inventory.areas:
            for view_name, view in area.views(inventory).items():
                if not view.empty:
                    tables[view_name] = view
    return tables


def write_dss_datasets(inventory: Inventory, dataset_names: Mapping[str, str] | None = None) -> None:
    """Inside DSS: write each table to the dataset of the same name, or the tables of dataset_names to its datasets.

    dataset_names maps a table to a dataset, e.g. {"codeenv_packages": "packages"}, and writes only those tables.
    A view is not a table: build pivots in DSS (Pivot recipe on codeenv_packages) rather than writing the matrix
    view, whose columns change from one run to the next.

    Raises:
        UnknownTableError: dataset_names names a table the inventory does not have.
    """
    if dataset_names is None:
        dataset_names = {table_name: table_name for table_name in inventory.table_names}
    unknown_tables = [name for name in dataset_names if name not in inventory.table_names]
    if unknown_tables:
        raise UnknownTableError(f"Not a table of the inventory: {unknown_tables}. Tables: {inventory.table_names}")

    import dataiku

    for table_name, dataset_name in dataset_names.items():
        dataiku.Dataset(dataset_name).write_with_schema(inventory[table_name])


def join_folder_path(*parts: str) -> str:
    """Join path parts with '/', without empty segments: ('', 'run', 'a.csv') -> 'run/a.csv'."""
    cleaned = [part.strip("/") for part in parts if part and part.strip("/")]
    return "/".join(cleaned)


def write_bytes(destination: Destination, relative_path: str, data: bytes) -> str:
    """Write bytes to 'relative_path' under a local directory or into a managed folder.

    Managed folders go through upload_data(), which works whatever the folder storage
    (server filesystem, S3, Azure, GCS, HDFS...). Returns the written location.
    """
    if isinstance(destination, (str, Path)):
        file_path = Path(destination) / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(data)
        return str(file_path)

    if not hasattr(destination, "upload_data"):
        raise DestinationError(
            f"Destination must be a local path (str or Path) or a dataiku.Folder, got {type(destination).__name__}"
        )
    folder_path = "/" + relative_path
    destination.upload_data(folder_path, data)
    return folder_path


def frame_to_csv_bytes(frame: pd.DataFrame, include_bom: bool = False) -> bytes:
    """DataFrame to CSV bytes: semicolon separator, UTF-8, with a BOM only when include_bom is True.

    The encoding is applied here because pandas ignores to_csv(encoding=...) when it returns a string.
    """
    encoding = "utf-8-sig" if include_bom else "utf-8"
    return str(frame.to_csv(sep=";", index=False)).encode(encoding)


def write_csv_files(
    inventory: Inventory,
    destination: Destination,
    prefix: str = "",
    sub_path: str = "",
    include_views: bool = True,
    include_bom: bool = False,
) -> list[str]:
    """Write each table and view of report_tables() as '<sub_path>/<table>.csv', UTF-8 with ';' separators.

    destination: local directory (str or Path) or dataiku.Folder.
    prefix: optional start of every file name, joined by '_': 'design-dev' gives 'design-dev_codeenv_packages.csv'.
    sub_path: optional sub-directory, e.g. a run date to keep a history.
    include_bom: start each file with a UTF-8 BOM, so that French Excel shows accents when the file is opened
        by double-click. Off by default: readers that decode plain UTF-8 (Python's csv module, shell tools)
        keep the BOM in the first column name.
    Returns the written locations.
    """
    written = []
    for table_name, frame in report_tables(inventory, include_views).items():
        file_name = f"{prefix}_{table_name}.csv" if prefix else f"{table_name}.csv"
        relative_path = join_folder_path(sub_path, file_name)
        written.append(write_bytes(destination, relative_path, frame_to_csv_bytes(frame, include_bom)))
    return written


def build_excel_bytes(inventory: Inventory, include_views: bool = True) -> bytes:
    """Workbook with one sheet per table and view of report_tables(), header row frozen. Needs openpyxl."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for table_name, frame in report_tables(inventory, include_views).items():
            sheet_name = table_name[:31]
            frame.to_excel(writer, sheet_name=sheet_name, index=False)
            writer.sheets[sheet_name].freeze_panes = "A2"
    return buffer.getvalue()


def write_excel(
    inventory: Inventory,
    destination: Destination,
    file_name: str = "dss_inventory.xlsx",
    sub_path: str = "",
    include_views: bool = True,
) -> str:
    """Write the workbook as '<sub_path>/<file_name>' to a local directory or a dataiku.Folder.

    Returns the written location.
    """
    relative_path = join_folder_path(sub_path, file_name)
    return write_bytes(destination, relative_path, build_excel_bytes(inventory, include_views))
