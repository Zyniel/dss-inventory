"""Outputs: DSS datasets, CSV and Excel files, written to a local directory or a managed folder."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pandas as pd

from dss_inventory.codeenvs.views import package_matrix, requested_issues, version_spread
from dss_inventory.inventory import DATASET_COLUMNS, CodeEnvFrames, DestinationError, UnknownTableError


def report_frames(frames: CodeEnvFrames, include_views: bool = True) -> dict[str, pd.DataFrame]:
    """The five datasets (always, even empty), then the views that are not empty."""
    tables = frames.as_dict()
    if include_views:
        views = {
            "matrix": package_matrix(frames.packages),
            "version_spread": version_spread(frames.packages),
            "requested_issues": requested_issues(frames.packages),
        }
        for view_name, view in views.items():
            if not view.empty:
                tables[view_name] = view
    return tables


def write_dss_datasets(frames: CodeEnvFrames, dataset_names: dict[str, str]) -> None:
    """Inside DSS: write DataFrames to datasets, e.g. {"packages": "codeenv_packages", "errors": "codeenv_errors"}.

    Keys must be packages, configs, permissions, nodes or errors: their schema is fixed, even when empty.
    Build pivots in DSS (Pivot recipe on packages) rather than writing the matrix view,
    whose columns change from one run to the next.
    """
    unknown_tables = [name for name in dataset_names if name not in DATASET_COLUMNS]
    if unknown_tables:
        raise UnknownTableError(f"Not a dataset table: {unknown_tables}. Use one of {list(DATASET_COLUMNS)}")

    import dataiku

    tables = frames.as_dict()
    for table_name, dataset_name in dataset_names.items():
        dataiku.Dataset(dataset_name).write_with_schema(tables[table_name])


# A destination is either a local directory (str or Path) or a dataiku.Folder object.
Destination = Any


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
    frames: CodeEnvFrames,
    destination: Destination,
    prefix: str = "codeenv",
    sub_path: str = "",
    include_views: bool = True,
    include_bom: bool = False,
) -> list[str]:
    """Write each table of report_frames() as '<sub_path>/<prefix>_<table>.csv', UTF-8 with ';' separators.

    destination: local directory (str or Path) or dataiku.Folder.
    sub_path: optional sub-directory, e.g. a run date to keep a history.
    include_bom: start each file with a UTF-8 BOM, so that French Excel shows accents when the file is opened
        by double-click. Off by default: readers that decode plain UTF-8 (Python's csv module, shell tools)
        keep the BOM in the first column name.
    Returns the written locations.
    """
    written = []
    for table_name, frame in report_frames(frames, include_views).items():
        relative_path = join_folder_path(sub_path, f"{prefix}_{table_name}.csv")
        written.append(write_bytes(destination, relative_path, frame_to_csv_bytes(frame, include_bom)))
    return written


def build_excel_bytes(frames: CodeEnvFrames, include_views: bool = True) -> bytes:
    """Workbook with one sheet per table of report_frames(), header row frozen. Needs openpyxl."""
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for table_name, frame in report_frames(frames, include_views).items():
            sheet_name = table_name[:31]
            frame.to_excel(writer, sheet_name=sheet_name, index=False)
            writer.sheets[sheet_name].freeze_panes = "A2"
    return buffer.getvalue()


def write_excel(
    frames: CodeEnvFrames,
    destination: Destination,
    file_name: str = "codeenv_inventory.xlsx",
    sub_path: str = "",
    include_views: bool = True,
) -> str:
    """Write the workbook as '<sub_path>/<file_name>' to a local directory or a dataiku.Folder.

    Returns the written location.
    """
    relative_path = join_folder_path(sub_path, file_name)
    return write_bytes(destination, relative_path, build_excel_bytes(frames, include_views))
