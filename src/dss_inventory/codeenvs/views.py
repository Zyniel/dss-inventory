"""Views on the packages table: one package, a package x env grid, version spread, requested issues."""

from __future__ import annotations

import json
from collections.abc import Iterable

import pandas as pd

from dss_inventory.codeenvs.requirements import normalize_package_name, version_sort_key
from dss_inventory.codeenvs.rows import STATUS_NOT_APPLICABLE, STATUS_OK


def env_labels(frame: pd.DataFrame) -> pd.Series:
    """One label per row: 'node/env_name', or 'node/env_name@version_id' on Automation versions."""
    labels = frame["node"].astype(str) + "/" + frame["env_name"].astype(str)
    if "version_id" in frame.columns:
        version_ids = frame["version_id"].fillna("").astype(str)
        version_suffix = ("@" + version_ids).where(version_ids != "", "")
        labels = labels + version_suffix
    return labels


def installed_cells(packages: pd.DataFrame) -> pd.DataFrame:
    """One row per installed package x env: package, env label and installed version label."""
    installed = packages[packages["is_installed"].astype(bool)]
    return pd.DataFrame(
        {"package": installed["package"], "env": env_labels(installed), "version": installed_version_labels(installed)}
    )


def installed_version_labels(packages: pd.DataFrame) -> pd.Series:
    """Installed version, or '<source>' when pip freeze gave none (editable, local, URL)."""
    source_labels = "<" + packages["install_source"].astype(str) + ">"
    return packages["installed_version"].where(packages["installed_version"].notna(), source_labels)


def find_package(packages: pd.DataFrame, package_name: str) -> pd.DataFrame:
    """Rows of the packages DataFrame for one package (any spelling), newest installed version first."""
    wanted = normalize_package_name(package_name)
    matches = packages[packages["package"] == wanted].copy()
    matches["_env"] = env_labels(matches)
    # Two sorts: by env, then by version with a stable sort (mergesort), so envs stay in order within a version
    matches = matches.sort_values("_env")
    matches = matches.sort_values(
        "installed_version", key=lambda versions: versions.map(version_sort_key), ascending=False, kind="mergesort"
    )
    return matches.drop(columns="_env").reset_index(drop=True)


def package_matrix(packages: pd.DataFrame, package_names: Iterable[str] | None = None) -> pd.DataFrame:
    """Package x code env grid of installed versions (empty string = not installed)."""
    all_envs = sorted(env_labels(packages).unique()) if not packages.empty else []
    cells = installed_cells(packages)
    if package_names:
        wanted = [normalize_package_name(name) for name in package_names]
        cells = cells[cells["package"].isin(wanted)]
    if cells.empty:
        return pd.DataFrame(columns=["package", "env_count"])

    matrix = cells.pivot_table(index="package", columns="env", values="version", aggfunc="first")
    matrix = matrix.reindex(columns=all_envs).fillna("")
    matrix.insert(0, "env_count", (matrix != "").sum(axis=1))
    matrix.columns.name = None
    return matrix.reset_index()


def version_spread(packages: pd.DataFrame, min_versions: int = 2) -> pd.DataFrame:
    """Packages installed in at least `min_versions` distinct versions across code envs."""
    columns = ["package", "version_count", "env_count", "versions", "envs_by_version"]
    cells = installed_cells(packages)
    if cells.empty:
        return pd.DataFrame(columns=columns)

    spread_rows = []
    for package, package_cells in cells.groupby("package"):
        envs_by_version: dict[str, list[str]] = {}
        for version, version_cells in package_cells.groupby("version"):
            envs_by_version[str(version)] = sorted(version_cells["env"])
        if len(envs_by_version) < min_versions:
            continue

        version_counts = []
        ordered_envs_by_version: dict[str, list[str]] = {}
        for version in sorted(envs_by_version, key=version_sort_key, reverse=True):
            version_counts.append(f"{version} ({len(envs_by_version[version])})")
            ordered_envs_by_version[version] = envs_by_version[version]
        spread_rows.append(
            {
                "package": package,
                "version_count": len(ordered_envs_by_version),
                "env_count": len(package_cells),
                "versions": " | ".join(version_counts),
                "envs_by_version": json.dumps(ordered_envs_by_version),
            }
        )
    spread = pd.DataFrame(spread_rows, columns=columns)
    spread = spread.sort_values(["version_count", "env_count", "package"], ascending=[False, False, True])
    return spread.reset_index(drop=True)


def requested_issues(packages: pd.DataFrame) -> pd.DataFrame:
    """Requested packages that need a look: missing, out of spec, unchecked or never built.

    OK rows and NOT_APPLICABLE rows (environment marker false for the env) are left out.
    """
    is_settled = packages["status"].isin([STATUS_OK, STATUS_NOT_APPLICABLE])
    is_issue = packages["is_requested"].astype(bool) & ~is_settled
    return packages[is_issue].reset_index(drop=True)
