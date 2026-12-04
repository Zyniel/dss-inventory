"""The code env area: every code env of a node, or one code env, as three tables.

    codeenv_packages     one row per code env (x version) x package: requested_spec next to installed_version, and
                         a status (STATUS_* in rows.py, defined in README.md)
    codeenv_configs      one row per code env (x version): interpreter, core package set, Jupyter, owner, containers,
                         one-line permissions summary; then creation (definition) and latest build, outcome, rebuild
                         and "spec changed since build" (build logs of Design-node Python envs only), naive UTC dates
    codeenv_permissions  one row per code env x grantee (owner, everyone, group, user)

Read-only: up to three GETs per code env (definition, log list, latest build log); no usage lookup. The caller needs
"Manage all code envs" (or admin) to read every env.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

import pandas as pd

from dss_inventory.codeenvs.build_logs import (
    BUILD_OUTCOME_FAILED,
    BUILD_OUTCOME_SUCCESS,
    CodeEnvHandle,
    read_build_columns,
)
from dss_inventory.codeenvs.rows import (
    CONFIGS_TABLE,
    GRANTEE_EVERYONE,
    GRANTEE_GROUP,
    GRANTEE_OWNER,
    GRANTEE_USER,
    PACKAGES_TABLE,
    PERMISSIONS_TABLE,
    STATUS_NO_INSTALLED_LIST,
    STATUS_NOT_APPLICABLE,
    STATUS_NOT_INSTALLED,
    STATUS_NOT_REQUESTED,
    STATUS_OK,
    STATUS_OUT_OF_SPEC,
    STATUS_UNCHECKED,
    VERSION_BLOCK_KEYS,
    build_config_row,
    build_package_rows,
    build_permission_rows,
    split_versions,
)
from dss_inventory.codeenvs.views import find_package, package_matrix, requested_issues, version_spread
from dss_inventory.inventory import (
    DEFAULT_NODE_LABEL,
    ERRORS_TABLE,
    AreaReadError,
    Inventory,
    InventoryError,
    Payload,
    Row,
    Table,
    describe_error,
    error_row,
)

__all__ = [
    "BUILD_OUTCOME_FAILED",
    "BUILD_OUTCOME_SUCCESS",
    "CONFIGS_TABLE",
    "GRANTEE_EVERYONE",
    "GRANTEE_GROUP",
    "GRANTEE_OWNER",
    "GRANTEE_USER",
    "PACKAGES_TABLE",
    "PERMISSIONS_TABLE",
    "STATUS_NOT_APPLICABLE",
    "STATUS_NOT_INSTALLED",
    "STATUS_NOT_REQUESTED",
    "STATUS_NO_INSTALLED_LIST",
    "STATUS_OK",
    "STATUS_OUT_OF_SPEC",
    "STATUS_UNCHECKED",
    "CodeEnvReadError",
    "CodeEnvs",
    "find_package",
    "package_matrix",
    "read_one",
    "requested_issues",
    "version_spread",
]

logger = logging.getLogger(__name__)

PYTHON_LANG = "PYTHON"
DEFAULT_LANGUAGES = (PYTHON_LANG,)
AREA_NAME = "codeenvs"


class CodeEnvReadError(InventoryError):
    """One code env could not be read (unknown env, missing rights) or its definition could not be parsed."""


class CodeEnvClient(Protocol):
    """The calls the code env area makes on a DSS client."""

    def list_code_envs(self) -> list[Payload]:
        """Every code env of the node: envLang, envName, deploymentMode..."""
        ...

    def get_code_env(self, env_lang: str, env_name: str) -> CodeEnvHandle:
        """A handle on one code env."""
        ...


@dataclass
class CodeEnvRows:
    """Rows accumulated while code envs are read, turned into the area's tables at the end."""

    packages: list[Row] = field(default_factory=list)
    configs: list[Row] = field(default_factory=list)
    permissions: list[Row] = field(default_factory=list)
    errors: list[Row] = field(default_factory=list)

    def add_code_env(self, node_label: str, summary: Payload, raw_env: Payload, include_raw_desc: bool) -> None:
        """Add every row of one code env definition (all its versions).

        summary is the env's entry in list_code_envs() (envLang, envName, deploymentMode...).
        """
        self.permissions.extend(build_permission_rows(node_label, summary, raw_env))
        for version_id, version_block in split_versions(raw_env):
            config_row = build_config_row(node_label, summary, raw_env, version_id, version_block, include_raw_desc)
            self.configs.append(config_row)
            self.packages.extend(build_package_rows(config_row, version_block))

    def add_rows(self, other: CodeEnvRows) -> None:
        """Append every row of another CodeEnvRows (one code env read on its own)."""
        self.packages.extend(other.packages)
        self.configs.extend(other.configs)
        self.permissions.extend(other.permissions)
        self.errors.extend(other.errors)

    def inventory(self, area: CodeEnvs) -> Inventory:
        """The area's three tables and the errors table, built from the rows."""
        rows: dict[Table, list[Row]] = {
            PACKAGES_TABLE: self.packages,
            CONFIGS_TABLE: self.configs,
            PERMISSIONS_TABLE: self.permissions,
            ERRORS_TABLE: self.errors,
        }
        return Inventory.from_rows(rows, [area])


def env_object(env_lang: Any, env_name: Any) -> str:
    """How a code env is named in the object column of inventory_errors: 'PYTHON/legacy_py39'."""
    return f"{env_lang}/{env_name}"


def has_readable_build_logs(env_lang: Any, raw_env: Payload) -> bool:
    """Whether the build columns are read from the env's logs: Python envs with the Design definition shape only.

    The definition of an Automation-node env holds its versions under one of VERSION_BLOCK_KEYS (see
    split_versions); its log names, like those of R envs, are not verified.
    """
    if env_lang != PYTHON_LANG:
        return False
    return not any(raw_env.get(key) for key in VERSION_BLOCK_KEYS)


def read_env_rows(client: CodeEnvClient, node_label: str, summary: Payload, include_raw_desc: bool) -> CodeEnvRows:
    """Read one code env (named by its list_code_envs() entry) and build all its rows.

    A build log that cannot be read or recognised leaves the build columns empty and adds an error row.
    Otherwise raises whatever the DSS client or the row builders raise: the callers decide the failure scope.
    """
    env_lang = summary.get("envLang")
    env_name = summary.get("envName")
    code_env = client.get_code_env(str(env_lang), str(env_name))
    raw_env = code_env.get_settings().get_raw()
    rows = CodeEnvRows()
    rows.add_code_env(node_label, summary, raw_env, include_raw_desc)
    if not has_readable_build_logs(env_lang, raw_env):
        return rows
    try:
        build_columns = read_build_columns(code_env, raw_env)
    except Exception as error:  # noqa: BLE001 - an unreadable log is an error row, the env's rows stay (ADR 0001)
        message = f"Cannot read the build logs (build columns left empty): {describe_error(error)}"
        rows.errors.append(error_row(node_label, AREA_NAME, env_object(env_lang, env_name), message))
        return rows
    for config_row in rows.configs:
        config_row.update(build_columns)
    return rows


def list_code_env_summaries(
    client: CodeEnvClient,
    languages: Iterable[str] = DEFAULT_LANGUAGES,
    name_pattern: str | None = None,
    node_label: str = DEFAULT_NODE_LABEL,
) -> list[Payload]:
    """Code envs of the given languages, optionally filtered by a regex on the name.

    Raises:
        AreaReadError: The node's code env list cannot be read (node down, wrong API key, missing rights).
        re.error: name_pattern is not a valid regular expression.
    """
    wanted_languages = {language.upper() for language in languages}
    name_regex = re.compile(name_pattern) if name_pattern else None

    try:
        all_summaries = client.list_code_envs()
    except Exception as error:  # any failure to list the envs means the area cannot be read
        raise AreaReadError(
            f"Node '{node_label}', area {AREA_NAME}: cannot list code envs ({describe_error(error)})"
        ) from error

    summaries = []
    for summary in all_summaries:
        if summary.get("envLang") not in wanted_languages:
            continue
        if name_regex and not name_regex.search(summary.get("envName", "")):
            continue
        summaries.append(summary)
    return summaries


class CodeEnvs:
    """The code env area: the code envs of the given languages, optionally filtered by a regex on their name.

    Args:
        languages: Code env languages to read: "PYTHON", "R".
        name_pattern: Regular expression searched in each env name; None for every env.
        include_raw_desc: Add raw_desc_json, each env's desc as JSON, as the last column of codeenv_configs.

    Raises:
        re.error: name_pattern is not a valid regular expression.
    """

    name = AREA_NAME
    tables: tuple[Table, ...] = (PACKAGES_TABLE, CONFIGS_TABLE, PERMISSIONS_TABLE)

    def __init__(
        self,
        languages: Iterable[str] = DEFAULT_LANGUAGES,
        name_pattern: str | None = None,
        include_raw_desc: bool = False,
    ) -> None:
        """Set the options of the area."""
        if name_pattern:
            re.compile(name_pattern)  # a setup error: fail before anything is read
        self.languages = tuple(language.upper() for language in languages)
        self.name_pattern = name_pattern
        self.include_raw_desc = include_raw_desc

    def read(self, client: CodeEnvClient, node_label: str) -> Inventory:
        """Every code env of the node behind the client, read one after the other.

        A code env that cannot be read or parsed becomes an error row and does not stop the read (ADR 0001).
        Progress is logged at INFO level on this module's logger.

        Raises:
            AreaReadError: The node's code env list cannot be read (node down, wrong API key, missing rights).
        """
        summaries = list_code_env_summaries(client, self.languages, self.name_pattern, node_label)
        rows = CodeEnvRows()
        for index, summary in enumerate(summaries, start=1):
            env_lang = summary.get("envLang")
            env_name = summary.get("envName")
            logger.info("[%d/%d] %s %s", index, len(summaries), env_lang, env_name)
            # Rows of one env are collected apart and kept only if the whole env was read and parsed.
            try:
                env_rows = read_env_rows(client, node_label, summary, self.include_raw_desc)
            except Exception as error:  # noqa: BLE001 - an env that cannot be read or parsed is an error row (ADR 0001)
                rows.errors.append(error_row(node_label, AREA_NAME, env_object(env_lang, env_name), error))
                continue
            rows.add_rows(env_rows)

        logger.info(
            "%s: %d envs/versions, %d package rows, %d permission rows, %d errors",
            node_label,
            len(rows.configs),
            len(rows.packages),
            len(rows.permissions),
            len(rows.errors),
        )
        return rows.inventory(self)

    def views(self, inventory: Inventory) -> dict[str, pd.DataFrame]:
        """Views on codeenv_packages for a report: package x env grid, version spread, requested issues."""
        packages = inventory[PACKAGES_TABLE.name]
        return {
            "codeenv_matrix": package_matrix(packages),
            "codeenv_version_spread": version_spread(packages),
            "codeenv_requested_issues": requested_issues(packages),
        }


def read_one(
    client: CodeEnvClient,
    env_name: str,
    env_lang: str = PYTHON_LANG,
    node_label: str = DEFAULT_NODE_LABEL,
    include_raw_desc: bool = False,
) -> Inventory:
    """One code env: the area's three tables, and inventory_errors when its build logs cannot be read.

    Raises:
        CodeEnvReadError: The env cannot be read (unknown env, missing rights) or its definition cannot be parsed.
    """
    # No list_code_envs() entry when reading one env by name: the row builders need only these two fields
    summary = {"envLang": env_lang, "envName": env_name}
    try:
        rows = read_env_rows(client, node_label, summary, include_raw_desc)
    except Exception as error:  # re-raised with the node and env named, chained to the cause
        raise CodeEnvReadError(
            f"Node '{node_label}', {env_lang} code env '{env_name}': {describe_error(error)}"
        ) from error
    return rows.inventory(CodeEnvs(languages=[env_lang], include_raw_desc=include_raw_desc))
