"""Code env inventory of a node: read one code env, or all code envs, through the client given.

Read-only: up to three GETs per code env (definition, log list, latest build log), plus the general settings once
per node for all code envs; no usage lookup.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Any

from dss_inventory.codeenvs.build_logs import read_build_columns
from dss_inventory.codeenvs.rows import (
    VERSION_BLOCK_KEYS,
    build_config_row,
    build_package_rows,
    build_permission_rows,
    split_versions,
)
from dss_inventory.inventory import (
    DEFAULT_NODE_LABEL,
    CodeEnvFrames,
    CodeEnvReadError,
    InventoryRows,
    NodeReadError,
    Payload,
    describe_error,
    error_row,
)
from dss_inventory.node import read_node_rows

logger = logging.getLogger(__name__)


PYTHON_LANG = "PYTHON"
DEFAULT_LANGUAGES = (PYTHON_LANG,)


def has_readable_build_logs(env_lang: Any, raw_env: Payload) -> bool:
    """Whether the build columns are read from the env's logs: Python envs with the Design definition shape only.

    The definition of an Automation-node env holds its versions under one of VERSION_BLOCK_KEYS (see
    split_versions); its log names, like those of R envs, are not verified.
    """
    if env_lang != PYTHON_LANG:
        return False
    return not any(raw_env.get(key) for key in VERSION_BLOCK_KEYS)


def add_code_env(
    rows: InventoryRows, node_label: str, summary: Payload, raw_env: Payload, include_raw_desc: bool
) -> None:
    """Add every row of one code env definition (all its versions) to rows.

    summary is the env's entry in list_code_envs() (envLang, envName, deploymentMode...).
    """
    rows.permissions.extend(build_permission_rows(node_label, summary, raw_env))
    for version_id, version_block in split_versions(raw_env):
        config_row = build_config_row(node_label, summary, raw_env, version_id, version_block, include_raw_desc)
        rows.configs.append(config_row)
        rows.packages.extend(build_package_rows(config_row, version_block))


def read_env_rows(client: Any, node_label: str, summary: Payload, include_raw_desc: bool) -> InventoryRows:
    """Read one code env (named by its list_code_envs() entry) and build all its rows.

    A build log that cannot be read or recognised leaves the build columns empty and adds an errors row.
    Otherwise raises whatever the DSS client or the row builders raise: the callers decide the failure scope.
    """
    code_env = client.get_code_env(summary.get("envLang"), summary.get("envName"))
    raw_env = code_env.get_settings().get_raw()
    rows = InventoryRows()
    add_code_env(rows, node_label, summary, raw_env, include_raw_desc)
    env_lang = summary.get("envLang")
    if not has_readable_build_logs(env_lang, raw_env):
        return rows
    try:
        build_columns = read_build_columns(code_env, raw_env)
    except Exception as error:  # noqa: BLE001 - an unreadable log is an error row, the env's rows stay (ADR 0001)
        message = f"Cannot read the build logs (build columns left empty): {describe_error(error)}"
        rows.errors.append(error_row(node_label, env_lang, summary.get("envName"), message))
        return rows
    for config_row in rows.configs:
        config_row.update(build_columns)
    return rows


def get_code_env_frames(
    client: Any,
    env_name: str,
    env_lang: str = "PYTHON",
    node_label: str = DEFAULT_NODE_LABEL,
    include_raw_desc: bool = False,
) -> CodeEnvFrames:
    """DataFrames for one code env. The nodes DataFrame stays empty: the node default env needs admin rights.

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
    return CodeEnvFrames.from_rows(rows)


def list_code_env_summaries(
    client: Any,
    languages: Iterable[str] = DEFAULT_LANGUAGES,
    name_pattern: str | None = None,
    node_label: str = DEFAULT_NODE_LABEL,
) -> list[Payload]:
    """Code envs of the given languages, optionally filtered by a regex on the name.

    Raises:
        NodeReadError: The node's code env list cannot be read (node down, wrong API key, missing rights).
        re.error: name_pattern is not a valid regular expression.
    """
    wanted_languages = {language.upper() for language in languages}
    name_regex = re.compile(name_pattern) if name_pattern else None

    try:
        all_summaries = client.list_code_envs()
    except Exception as error:  # any failure to list the envs means the node cannot be read
        raise NodeReadError(f"Node '{node_label}': cannot list code envs ({describe_error(error)})") from error

    summaries = []
    for summary in all_summaries:
        if summary.get("envLang") not in wanted_languages:
            continue
        if name_regex and not name_regex.search(summary.get("envName", "")):
            continue
        summaries.append(summary)
    return summaries


def get_all_code_env_frames(
    client: Any,
    node_label: str = DEFAULT_NODE_LABEL,
    languages: Iterable[str] = DEFAULT_LANGUAGES,
    name_pattern: str | None = None,
    include_raw_desc: bool = False,
) -> CodeEnvFrames:
    """DataFrames for every code env of a node (filtered by language and name regex), and the node's own row.

    A code env that cannot be read or parsed goes to the errors DataFrame and does not stop the run; so does a
    node default env that cannot be read. Progress is logged at INFO level on this module's logger.

    Raises:
        NodeReadError: The node's code env list cannot be read (node down, wrong API key, missing rights).
    """
    rows = InventoryRows()
    summaries = list_code_env_summaries(client, languages, name_pattern, node_label)
    rows.add_rows(read_node_rows(client, node_label))

    for index, summary in enumerate(summaries, start=1):
        env_lang = summary.get("envLang")
        env_name = summary.get("envName")
        logger.info("[%d/%d] %s %s", index, len(summaries), env_lang, env_name)
        # Rows of one env are collected apart and kept only if the whole env was read and parsed.
        try:
            env_rows = read_env_rows(client, node_label, summary, include_raw_desc)
        except Exception as error:  # noqa: BLE001 - an env that cannot be read or parsed is an error row (ADR 0001)
            rows.errors.append(error_row(node_label, env_lang, env_name, error))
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
    return CodeEnvFrames.from_rows(rows)
