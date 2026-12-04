"""The code env tables (codeenv_packages, codeenv_configs, codeenv_permissions) and their rows, from a definition.

A definition comes from client.get_code_env(lang, name).get_settings().get_raw(): Design-node envs hold their
settings and package lists at the top level, Automation-node envs under one of VERSION_BLOCK_KEYS.
"""

from __future__ import annotations

import json
from typing import Any, TypedDict

from dss_inventory.codeenvs.build_logs import BUILD_COLUMNS, empty_build_columns
from dss_inventory.codeenvs.requirements import (
    KIND_OPTION,
    KIND_REQUIREMENT,
    InstalledLine,
    RequestedLine,
    clean_lines,
    conda_to_pip_line,
    env_python_version,
    marker_applies,
    parse_installed_line,
    parse_requested_line,
    specifier_allows,
)
from dss_inventory.inventory import Payload, Row, Table, utc_timestamp

# Status of a code env x package row (status column of codeenv_packages), set by compute_status:
#   OK                 requested and installed, at a version the request allows
#   OUT_OF_SPEC        requested and installed, at a version the request does not allow
#   UNCHECKED          requested, but not checkable: URL, editable, odd specifier, unknown version or marker
#   NOT_INSTALLED      requested, and absent from the env's installed package list
#   NO_INSTALLED_LIST  requested, and the env has no installed package list (usually an env never built)
#   NOT_REQUESTED      not requested, but installed: a core package, a dependency, or installed another way
#   NOT_APPLICABLE     requested only under environment markers that are false for this env
STATUS_OK = "OK"
STATUS_OUT_OF_SPEC = "OUT_OF_SPEC"
STATUS_UNCHECKED = "UNCHECKED"
STATUS_NOT_INSTALLED = "NOT_INSTALLED"
STATUS_NO_INSTALLED_LIST = "NO_INSTALLED_LIST"
STATUS_NOT_REQUESTED = "NOT_REQUESTED"
STATUS_NOT_APPLICABLE = "NOT_APPLICABLE"


# Grantee type of a codeenv_permissions row (grantee_type column), set by build_permission_rows and read_grant:
#   owner     the env owner, who implicitly holds every right
#   everyone  every user, when "Usable by all" is on: use only
#   group     a group given an explicit permission
#   user      a single user given an explicit permission
GRANTEE_OWNER = "owner"
GRANTEE_EVERYONE = "everyone"
GRANTEE_GROUP = "group"
GRANTEE_USER = "user"


# Keys under which an Automation-node definition holds its versions (see split_versions); a Design-node definition
# has none of them.
VERSION_BLOCK_KEYS = ("versions", "currentVersion", "noVersion")

# One row per code env (x version) x package: requested_spec next to installed_version, and a status.
PACKAGES_TABLE = Table(
    "codeenv_packages",
    (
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
    ),
)
# One row per code env (x version): its settings, then its creation (definition) and build columns (build logs).
CONFIGS_TABLE = Table(
    "codeenv_configs",
    (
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
    ),
    date_columns=("created_date", "last_build_date", "last_rebuild_date"),
)
# One row per code env x grantee (owner, everyone, group, user), never per version.
PERMISSIONS_TABLE = Table(
    "codeenv_permissions",
    (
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
    ),
)


def first_setting(key: str, *sources: Payload) -> Any:
    """Value of `key` in the first source where it is set (not None); sources go from most to least specific."""
    for source in sources:
        value = source.get(key)
        if value is not None:
            return value
    return None


def split_versions(raw_env: Payload) -> list[tuple[str, Payload]]:
    """Return (version_id, version_block) pairs; a version block holds the package lists and the version's desc.

    Design node: one block, the definition itself.
    Automation node: each entry of 'versions' (versioned envs), 'currentVersion'
    (single-version envs) or 'noVersion' (plugin and external envs).
    """
    versions = raw_env.get("versions")
    if versions:
        pairs = []
        for version in versions:
            pairs.append((str(version.get("versionId", "")), version))
        return pairs
    if raw_env.get("currentVersion"):
        current = raw_env["currentVersion"]
        return [(str(current.get("versionId", "current")), current)]
    if raw_env.get("noVersion"):
        return [("", raw_env["noVersion"])]
    return [("", raw_env)]


def read_deployment_mode(summary: Payload, raw_env: Payload) -> Any:
    """Deployment mode from the definition, or from the env list entry."""
    return first_setting("deploymentMode", raw_env, summary)


def read_env_owner(raw_env: Payload) -> Any:
    """Owner: in desc on Design nodes, at the top level on Automation nodes."""
    env_desc = raw_env.get("desc") or {}
    return first_setting("owner", env_desc, raw_env)


class Grant(TypedDict):
    """One decoded DSS permission entry: who, and which rights. Its keys are codeenv_permissions columns."""

    grantee_type: str  # GRANTEE_GROUP or GRANTEE_USER
    grantee: Any  # group or user name as DSS returns it
    can_use: bool
    can_update: bool
    can_manage_users: bool


def read_grant(permission: Payload) -> Grant:
    """One DSS permission entry ({'group' or 'user', 'use', 'update', 'manageUsers'}) as grantee and rights."""
    if permission.get("group"):
        grantee_type = GRANTEE_GROUP
        grantee = permission["group"]
    else:
        grantee_type = GRANTEE_USER
        grantee = permission.get("user")
    return {
        "grantee_type": grantee_type,
        "grantee": grantee,
        "can_use": bool(permission.get("use")),
        "can_update": bool(permission.get("update")),
        "can_manage_users": bool(permission.get("manageUsers")),
    }


def format_permissions(permissions: list[Payload] | None) -> str:
    """Compact text for codeenv_configs: 'group:use+update+manage; user:use'."""
    if not permissions:
        return ""
    parts = []
    for permission in permissions:
        grant = read_grant(permission)
        rights = []
        if grant["can_use"]:
            rights.append("use")
        if grant["can_update"]:
            rights.append("update")
        if grant["can_manage_users"]:
            rights.append("manage")
        if not rights:
            rights.append("none")
        parts.append(f"{grant['grantee']}:{'+'.join(rights)}")
    return "; ".join(parts)


def build_config_row(
    node_label: str,
    summary: Payload,
    raw_env: Payload,
    version_id: str,
    version_block: Payload,
    include_raw_desc: bool,
) -> Row:
    """One row of codeenv_configs for a code env (or one version of it on an Automation node).

    Settings are looked up in the version's desc first, then in the env's desc (then the env's top level
    or its list entry for the few settings that can live there).
    """
    version_desc = version_block.get("desc") or {}
    env_desc = raw_env.get("desc") or {}

    pip_lines = clean_lines(version_block.get("specPackageList"))
    option_lines = []
    for line in pip_lines:
        if parse_requested_line(line)["kind"] == KIND_OPTION:
            option_lines.append(line)
    container_confs = first_setting("containerConfs", version_desc, env_desc, raw_env) or []
    creation_tag = first_setting("creationTag", version_desc, env_desc, raw_env) or {}
    creator = creation_tag.get("lastModifiedBy") or {}

    row: Row = {
        "node": node_label,
        "env_lang": summary.get("envLang"),
        "env_name": summary.get("envName"),
        "version_id": version_id,
        "deployment_mode": read_deployment_mode(summary, raw_env),
        "python_interpreter": first_setting("pythonInterpreter", version_desc, env_desc, summary),
        "install_core_packages": first_setting("installCorePackages", version_desc, env_desc),
        "core_packages_set": first_setting("corePackagesSet", version_desc, env_desc),
        "install_jupyter_support": first_setting("installJupyterSupport", version_desc, env_desc),
        "conda": first_setting("conda", version_desc, env_desc),
        "env_owner": read_env_owner(raw_env),
        "usable_by_all": bool(raw_env.get("usableByAll")),
        "permissions_summary": format_permissions(raw_env.get("permissions")),
        "all_container_confs": first_setting("allContainerConfs", version_desc, env_desc, raw_env),
        "container_confs": " ".join(container_confs),
        "requested_count": len(pip_lines) - len(option_lines),
        "requested_options": " ".join(option_lines),
        "installed_count": len(clean_lines(version_block.get("actualPackageList"))),
        "conda_spec_count": len(clean_lines(version_block.get("specCondaEnvironment"))),
        "created_date": utc_timestamp(creation_tag.get("lastModifiedOn")),
        "created_by": creator.get("login"),
        **empty_build_columns(),  # filled by read_env_rows from the env's build logs
    }
    if include_raw_desc:
        row["raw_desc_json"] = json.dumps(version_desc or env_desc, sort_keys=True)
    return row


def build_permission_rows(node_label: str, summary: Payload, raw_env: Payload) -> list[Row]:
    """Rows of codeenv_permissions: owner, 'everyone' if usable by all, then each group or user.

    Permissions are set on the env, not on its versions, so Automation envs get one set of rows.
    """
    owner = read_env_owner(raw_env)
    usable_by_all = bool(raw_env.get("usableByAll"))
    base_row: Row = {
        "node": node_label,
        "env_lang": summary.get("envLang"),
        "env_name": summary.get("envName"),
        "deployment_mode": read_deployment_mode(summary, raw_env),
        "env_owner": owner,
        "usable_by_all": usable_by_all,
    }

    rows = []
    if owner:
        rows.append(
            {
                **base_row,
                "grantee_type": GRANTEE_OWNER,
                "grantee": owner,
                "can_use": True,
                "can_update": True,
                "can_manage_users": True,
            }
        )
    if usable_by_all:
        rows.append(
            {
                **base_row,
                "grantee_type": GRANTEE_EVERYONE,
                "grantee": "*",
                "can_use": True,
                "can_update": False,
                "can_manage_users": False,
            }
        )
    for permission in raw_env.get("permissions") or []:
        rows.append({**base_row, **read_grant(permission)})
    return rows


def requested_by_package(version_block: Payload) -> dict[str, list[RequestedLine]]:
    """Requested lines grouped by normalised package name (pip spec, then conda spec)."""
    grouped: dict[str, list[RequestedLine]] = {}
    for line in clean_lines(version_block.get("specPackageList")):
        parsed = parse_requested_line(line)
        if parsed["package_normalized"]:
            grouped.setdefault(parsed["package_normalized"], []).append(parsed)
    for line in clean_lines(version_block.get("specCondaEnvironment")):
        parsed = parse_requested_line(conda_to_pip_line(line))
        parsed["raw_line"] = f"conda: {line}"
        if parsed["package_normalized"]:
            grouped.setdefault(parsed["package_normalized"], []).append(parsed)
    return grouped


def installed_by_package(version_block: Payload) -> dict[str, InstalledLine]:
    """Installed packages keyed by normalised name (pip freeze lines)."""
    installed: dict[str, InstalledLine] = {}
    for line in clean_lines(version_block.get("actualPackageList")):
        parsed = parse_installed_line(line)
        if parsed["package_normalized"]:
            installed[parsed["package_normalized"]] = parsed
    return installed


def compute_status(
    requested_lines: list[RequestedLine],
    installed: InstalledLine | None,
    has_installed_list: bool,
    python_version: str | None,
) -> str:
    """Status of one code env x package row (see the STATUS_* constants).

    Requested lines whose environment marker is false for this env are left out; when that leaves none,
    the status is NOT_APPLICABLE. A line whose marker cannot be evaluated may or may not apply, so it can
    never prove a package missing or out of spec: it gives UNCHECKED instead.
    """
    if not requested_lines:
        return STATUS_NOT_REQUESTED

    applicable_lines = []  # (requested line, True when it surely applies, False when its marker is unknown)
    for requested in requested_lines:
        applies = marker_applies(requested["marker"], python_version)
        if applies is False:
            continue
        applicable_lines.append((requested, applies is True))
    if not applicable_lines:
        return STATUS_NOT_APPLICABLE

    surely_requested = any(surely_applies for _requested, surely_applies in applicable_lines)
    if installed is None:
        if not has_installed_list:
            return STATUS_NO_INSTALLED_LIST
        return STATUS_NOT_INSTALLED if surely_requested else STATUS_UNCHECKED
    if installed["version"] is None:
        return STATUS_UNCHECKED

    verdicts = []
    for requested, surely_applies in applicable_lines:
        if requested["kind"] != KIND_REQUIREMENT:
            return STATUS_UNCHECKED
        allowed = specifier_allows(requested["specifier"], installed["version"])
        if allowed is False and not surely_applies:
            allowed = None  # out of spec only if the line applies, which cannot be told
        verdicts.append(allowed)
    if False in verdicts:
        return STATUS_OUT_OF_SPEC
    if None in verdicts:
        return STATUS_UNCHECKED
    return STATUS_OK


def build_package_rows(config_row: Row, version_block: Payload) -> list[Row]:
    """Rows of codeenv_packages: every package requested and/or installed in this env (version)."""
    requested = requested_by_package(version_block)
    installed = installed_by_package(version_block)
    has_installed_list = bool(installed)
    python_version = env_python_version(config_row["python_interpreter"])  # to evaluate environment markers

    rows = []
    for package in sorted(set(requested) | set(installed)):
        requested_lines = requested.get(package, [])
        installed_package = installed.get(package)

        raw_lines = []
        specifiers = []
        pinned_version = None
        for line in requested_lines:
            raw_lines.append(line["raw_line"])
            if line["specifier"]:
                specifiers.append(line["specifier"])
            if pinned_version is None and line["pinned_version"]:
                pinned_version = line["pinned_version"]

        if installed_package is not None:
            display_name = installed_package["package"]
            installed_version = installed_package["version"]
            install_source = installed_package["source"]
        else:
            display_name = requested_lines[0]["package"]
            installed_version = None
            install_source = None

        rows.append(
            {
                "node": config_row["node"],
                "env_lang": config_row["env_lang"],
                "env_name": config_row["env_name"],
                "version_id": config_row["version_id"],
                "deployment_mode": config_row["deployment_mode"],
                "python_interpreter": config_row["python_interpreter"],
                "core_packages_set": config_row["core_packages_set"],
                "package": package,
                "package_name": display_name,
                "is_requested": bool(requested_lines),
                "requested_spec": " | ".join(raw_lines),
                "requested_specifier": ",".join(specifiers),
                "requested_pinned_version": pinned_version,
                "is_installed": installed_package is not None,
                "installed_version": installed_version,
                "install_source": install_source,
                "status": compute_status(requested_lines, installed_package, has_installed_list, python_version),
            }
        )
    return rows
