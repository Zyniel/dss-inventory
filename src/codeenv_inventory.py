"""Code env inventory for DSS: configuration, requested packages, installed packages, permissions.

Everything comes out as pandas DataFrames, for one code env or for all code envs of a node.
Read-only: up to three GETs per code env (definition, log list, latest build log), plus the general settings once
per node for all code envs; no usage lookup.

    import dataiku
    import codeenv_inventory as cei

    client = dataiku.api_client()

    # One code env
    frames = cei.get_code_env_frames(client, "cdp-std-py310-2026q4")
    frames.packages

    # All code envs of the node
    frames = cei.get_all_code_env_frames(client, node_label="design-prod")
    frames.packages, frames.configs, frames.permissions, frames.nodes, frames.errors

To read another node, pass dataikuapi.DSSClient(url, api_key) instead of dataiku.api_client(),
and merge several nodes with CodeEnvFrames.concat([...]).

The five DataFrames (columns fixed by DATASET_COLUMNS, kept even when empty):

    packages     one row per code env x package: requested_spec next to installed_version, and a status
                 env_name  | package  | requested_spec  | installed_version | status
                 std-py310 | pandas   |                 | 2.2.3             | NOT_REQUESTED (core or dependency)
                 std-py310 | xlrd     | xlrd==2.0.2     | 2.0.2             | OK
                 legacy    | requests | requests==2.31  | 2.28.0            | OUT_OF_SPEC
                 legacy    | openpyxl | openpyxl        |                   | NOT_INSTALLED
    configs      one row per code env (per version on Automation nodes): interpreter, core package set,
                 Jupyter, owner, containers, one-line permissions summary; then creation (definition) and
                 latest build, outcome, rebuild and "spec changed since build" (build logs of Design-node
                 Python envs only), dates in naive UTC
    permissions  one row per code env x grantee (owner, everyone, group, user) with can_use / can_update /
                 can_manage_users
    nodes        one row per node (all code envs only): default_python_env, the code env its projects get
                 when they choose none, BUILTIN for DSS's built-in env, empty when it could not be read
    errors       code envs, or whole nodes, that could not be read

packages, configs, permissions and errors share the identity columns node, env_lang, env_name
(+ version_id where it applies); nodes has node only.

Optional views built from frames.packages: find_package(), package_matrix(), version_spread(),
requested_issues(). Outputs: write_dss_datasets(), write_csv_files(), write_excel(), the last two
to a local directory or a dataiku.Folder. CSV files are UTF-8 without a BOM unless include_bom=True.

Tested against dataiku-api-client 13.2.4 and pandas 2.2. The caller needs "Manage all code envs"
(or admin) to read every env, and admin to read the node default env (otherwise a row in errors).
"""

from __future__ import annotations

import io
import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Final, Literal, TypedDict

import pandas as pd

logger = logging.getLogger(__name__)

# One output row: its keys are dataset columns.
Row = dict[str, Any]
# Raw JSON from the DSS API: a code env definition, an entry of the env list, a permission.
Payload = dict[str, Any]

PYTHON_LANG = "PYTHON"
DEFAULT_LANGUAGES = (PYTHON_LANG,)
DEFAULT_NODE_LABEL = "local"

REQUIREMENT_PATTERN = re.compile(
    r"""^\s*
    (?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)      # distribution name
    \s*(?:\[[^\]]*\])?                        # optional [extras], ignored
    \s*(?P<rest>.*)$                          # version specifier, URL and/or marker
    """,
    re.VERBOSE,
)
# Package name in a URL's egg fragment: 'git+https://host/repo.git#egg=mylib' -> mylib
EGG_PATTERN = re.compile(r"[#&]egg=(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)")
# Inline comment: whitespace then '#'. A '#' with no whitespace before it is a URL fragment (#egg=...).
INLINE_COMMENT_PATTERN = re.compile(r"\s+#")
# Marker after a URL: whitespace then ';' (PEP 508). A ';' with no whitespace before it belongs to the URL.
URL_MARKER_PATTERN = re.compile(r"\s+;")
SDIST_SUFFIXES = (".tar.gz", ".tar.bz2", ".zip")
# Plain release number: '1', '1.2', '1.2.0'.
RELEASE_PATTERN = re.compile(r"^\d+(\.\d+)*$")
# DSS interpreter name: PYTHON310 -> Python 3.10.
INTERPRETER_PATTERN = re.compile(r"^PYTHON(?P<major>\d)(?P<minor>\d+)$")
# Marker variables of a DSS node's platform (Linux). The others come from the Python running this module.
LINUX_MARKER_ENVIRONMENT = {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix"}
# Marker variables DSS does not record for a node: hardware, kernel, full Python version.
NODE_ONLY_MARKER_PATTERN = re.compile(
    r"\b(platform_machine|platform_release|platform_version|python_full_version|implementation_version)\b"
)
# conda 'name=version' or 'name=version=build' (single '=' signs)
CONDA_PIN_PATTERN = re.compile(r"^(?P<name>[A-Za-z0-9._-]+)=(?P<version>[^=<>!~\s]+)(?:=(?P<build>\S+))?$")

# Status of a code env x package row (status column of packages), set by compute_status:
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

# Kind of a line in an env's requested package list, set by parse_requested_line:
#   requirement  name with an optional version specifier: the only kind whose version can be checked
#   url          name @ URL, or a bare URL (VCS, wheel, sdist)
#   editable     -e <path or VCS URL>
#   option       pip option line (--extra-index-url ...), no package
#   unparsed     any other line
KIND_REQUIREMENT: Final = "requirement"
KIND_URL: Final = "url"
KIND_EDITABLE: Final = "editable"
KIND_OPTION: Final = "option"
KIND_UNPARSED: Final = "unparsed"
# Final keeps each KIND_* value's literal type, so mypy checks the constants against this alias.
LineKind = Literal["requirement", "url", "editable", "option", "unparsed"]

# Install source of a package (install_source column of packages), set by parse_installed_line:
#   pypi      'name==version': installed from a package index
#   local     'name @ file:///...': installed from a local file
#   url       'name @ https://...': installed from a URL
#   editable  '-e ...': installed in editable mode
#   other     an R package line, or a line in no known form (parsed best effort)
SOURCE_PYPI: Final = "pypi"
SOURCE_LOCAL: Final = "local"
SOURCE_URL: Final = "url"
SOURCE_EDITABLE: Final = "editable"
SOURCE_OTHER: Final = "other"
# Final keeps each SOURCE_* value's literal type, so mypy checks the constants against this alias.
InstallSource = Literal["pypi", "local", "url", "editable", "other"]

# Grantee type of a permissions row (grantee_type column), set by build_permission_rows and read_grant:
#   owner     the env owner, who implicitly holds every right
#   everyone  every user, when "Usable by all" is on: use only
#   group     a group given an explicit permission
#   user      a single user given an explicit permission
GRANTEE_OWNER = "owner"
GRANTEE_EVERYONE = "everyone"
GRANTEE_GROUP = "group"
GRANTEE_USER = "user"

# default_python_env of a node with no default set: its projects get the built-in env, not a code env.
BUILTIN_ENV = "BUILTIN"

# Keys under which an Automation-node definition holds its versions (see split_versions); a Design-node definition
# has none of them.
VERSION_BLOCK_KEYS = ("versions", "currentVersion", "noVersion")
# Logs of a Design-node Python env that record its builds (names in list_logs()): the creation build, written
# once, and every later update or rebuild, appended to one file. Only these envs have their logs read: the logs of
# Automation-node and R envs are not verified (see has_readable_build_logs).
CREATE_LOG_NAME = "createPythonEnv.log"
UPDATE_LOG_NAME = "updateEnvAccordingToSpec.log"
# Step banner of a build log: the step title, a '*' line, then who started the build and when, in server time:
#   * install packages
#   *
#   * <AC:user:admin> at 2026/12/03 15:22:57.703
BANNER_PATTERN = re.compile(
    r"^\* (?P<title>[^\n]+)\n\*\n"
    r"\* <AC:(?P<actor_kind>user|api):(?P<actor>[^>\n]+)> at (?P<time>\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\.\d{3})$",
    re.MULTILINE,
)
BANNER_TIME_FORMAT = "%Y/%m/%d %H:%M:%S.%f"
# Each attempt of the update log writes this, then the list it installs (requested list, then DSS's mandatory list),
# up to the next banner. The text can follow the end of the previous line, so it is searched anywhere.
REQUIREMENTS_MARKER = "Installing from Pip requirements:"
# Step titles of build log banners: the package install, the listing of installed packages after it, and the
# first step of a rebuild (it deletes the env before creating it again).
STEP_INSTALL_PACKAGES = "install packages"
STEP_LIST_PACKAGES = "list packages"
STEP_CLEAR_ENVIRONMENT = "clear environment"
# Banner times are in the node's own time zone. Its offset to UTC is the gap between the latest build log's last
# write (UTC, from list_logs()) and that log's last banner, rounded to a multiple of this step...
TIME_ZONE_STEP_SECONDS = 15 * 60
# ...and trusted only when the gap is this close to the multiple: the last step of a build runs for well under a
# second, so a larger difference means the gap is not a time zone offset.
TIME_ZONE_TOLERANCE_SECONDS = 5 * 60

# Outcome of an env's latest build attempt (last_build_outcome column of configs), set by build_outcome:
#   SUCCESS  DSS listed the installed packages after the last package install of the latest build log
#   FAILED   the last package install stopped before DSS listed the installed packages, or none was reached
BUILD_OUTCOME_SUCCESS = "SUCCESS"
BUILD_OUTCOME_FAILED = "FAILED"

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


# ---------------------------------------------------------------------------
# Parsing requirement and pip freeze lines
# ---------------------------------------------------------------------------


class RequestedLine(TypedDict):
    """One parsed line of a requested package list (pip requirements or converted conda spec)."""

    package: str | None  # as written; None for options and unnamed URLs
    package_normalized: str | None  # PEP 503 name, the join key with installed packages
    specifier: str  # '==1.0', '>=1,<2', '@ <url>' or ''
    pinned_version: str | None  # X for an exact pin '==X', else None
    marker: str  # environment marker after ';', or ''
    kind: LineKind  # one of the KIND_* constants
    raw_line: str  # the line as requested, shown in requested_spec


class InstalledLine(TypedDict):
    """One parsed line of an installed package list (pip freeze format)."""

    package: str | None
    package_normalized: str | None
    version: str | None  # None for editable, local and URL installs
    source: InstallSource  # one of the SOURCE_* constants
    raw_line: str


def normalize_package_name(name: str) -> str:
    """PEP 503 normalisation, so 'XlsxWriter', 'xlsxwriter' and 'xlsx_writer' compare equal."""
    return re.sub(r"[-_.]+", "-", name).lower().strip()


def clean_lines(text: str | None) -> list[str]:
    """Split a multi-line spec, drop blank lines and full-line comments, strip trailing comments."""
    lines: list[str] = []
    if not text:
        return lines
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = INLINE_COMMENT_PATTERN.split(line, maxsplit=1)[0].strip()
        lines.append(line)
    return lines


def exact_pin_version(specifier: str) -> str | None:
    """Return X for '==X' or '===X' alone; None for ranges, wildcards or several clauses."""
    if "," in specifier:
        return None
    for operator in ("===", "=="):
        if specifier.startswith(operator):
            version = specifier[len(operator) :].strip()
            if version and "*" not in version:
                return version
    return None


def name_from_archive_url(url: str) -> str | None:
    """Distribution name from a wheel or sdist URL, None for anything else (VCS URL, local directory).

    A wheel file is '<name>-<version>-<tags>.whl' with '-' in the name escaped to '_', so the name ends at the
    first '-'. An sdist is '<name>-<version>.tar.gz' (or .zip), so the name ends at the last '-'.
    """
    path = url.split("#", 1)[0].split("?", 1)[0]
    file_name = path.rstrip("/").rsplit("/", 1)[-1]
    if file_name.endswith(".whl"):
        return file_name.split("-", 1)[0] or None
    for suffix in SDIST_SUFFIXES:
        if file_name.endswith(suffix):
            stem = file_name[: -len(suffix)]
            if "-" in stem:
                return stem.rsplit("-", 1)[0]
    return None


def parse_requested_line(line: str) -> RequestedLine:
    """Parse one requirements line. pinned_version is filled only for an exact pin (==X, not ==X.*)."""
    parsed: RequestedLine = {
        "package": None,
        "package_normalized": None,
        "specifier": "",
        "pinned_version": None,
        "marker": "",
        "kind": KIND_UNPARSED,
        "raw_line": line,
    }

    if line.startswith(("-e ", "--editable")):
        parsed["kind"] = KIND_EDITABLE
    elif line.startswith("-"):
        parsed["kind"] = KIND_OPTION
        return parsed
    elif line.startswith(("git+", "http:", "https:", "file:")):
        parsed["kind"] = KIND_URL

    if parsed["kind"] in (KIND_EDITABLE, KIND_URL):
        url_and_marker = URL_MARKER_PATTERN.split(line, maxsplit=1)
        url = url_and_marker[0]
        if len(url_and_marker) == 2:
            parsed["marker"] = url_and_marker[1].strip()
        egg_match = EGG_PATTERN.search(url)
        if egg_match:
            url_package = egg_match.group("name")
        else:
            url_package = name_from_archive_url(url)
        if url_package:
            parsed["package"] = url_package
            parsed["package_normalized"] = normalize_package_name(url_package)
        return parsed

    match = REQUIREMENT_PATTERN.match(line)
    if not match:
        return parsed

    name = match.group("name")
    rest = match.group("rest").strip()
    if ";" in rest:
        rest, marker = rest.split(";", 1)
        rest = rest.strip()
        parsed["marker"] = marker.strip()

    parsed["package"] = name
    parsed["package_normalized"] = normalize_package_name(name)

    if rest.startswith("@"):
        parsed["kind"] = KIND_URL
        parsed["specifier"] = rest
        return parsed

    parsed["kind"] = KIND_REQUIREMENT
    parsed["specifier"] = rest.replace(" ", "")
    parsed["pinned_version"] = exact_pin_version(parsed["specifier"])
    return parsed


def conda_to_pip_line(line: str) -> str:
    """Turn one conda spec line into a pip requirement line.

    'conda-forge::numpy' drops the channel. In conda a single '=' is a prefix match, so 'numpy=1.26' becomes
    'numpy==1.26.*'. 'numpy=1.26.4=py310h_0' (version and build) pins the version: 'numpy==1.26.4'.
    Other forms ('numpy>=1.2', 'numpy==1.26.4') are already pip syntax and are left as they are.
    """
    if "::" in line:
        line = line.split("::", 1)[1]
    conda_pin = CONDA_PIN_PATTERN.match(line)
    if not conda_pin:
        return line

    name = conda_pin.group("name")
    version = conda_pin.group("version")
    if conda_pin.group("build") or version.endswith("*"):
        return f"{name}=={version}"
    return f"{name}=={version}.*"


def parse_installed_line(line: str) -> InstalledLine:
    """Parse one 'pip freeze' line: 'name==1.0', 'name @ file:///...', '-e git+...#egg=name'."""
    parsed: InstalledLine = {
        "package": None,
        "package_normalized": None,
        "version": None,
        "source": SOURCE_PYPI,
        "raw_line": line,
    }

    if line.startswith(("-e ", "--editable")):
        parsed["source"] = SOURCE_EDITABLE
        egg_match = EGG_PATTERN.search(line)
        if egg_match:
            parsed["package"] = egg_match.group("name")
    elif " @ " in line:
        name, location = line.split(" @ ", 1)
        parsed["package"] = name.strip()
        if location.strip().startswith("file:"):
            parsed["source"] = SOURCE_LOCAL
        else:
            parsed["source"] = SOURCE_URL
    elif "==" in line:
        # 'name==1.0', or 'name===1.0' (arbitrary equality): the extra '=' is stripped from the version
        name, version = line.split("==", 1)
        parsed["package"] = name.strip()
        parsed["version"] = version.lstrip("=").strip()
    else:
        # R envs and unexpected lines: keep "name version" or "name" as best effort
        tokens = line.replace('"', " ").replace(",", " ").split()
        if tokens:
            parsed["package"] = tokens[0]
            if len(tokens) > 1:
                parsed["version"] = tokens[1]
            parsed["source"] = SOURCE_OTHER

    if parsed["package"]:
        parsed["package_normalized"] = normalize_package_name(parsed["package"])
    return parsed


def release_numbers(version: str) -> list[int] | None:
    """[1, 2] for '1.2' or '1.2.0' (trailing zeros dropped); None when the version is not plain numbers."""
    if not RELEASE_PATTERN.match(version):
        return None
    numbers = [int(part) for part in version.split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return numbers


def same_version_without_packaging(pinned: str, installed: str) -> bool:
    """Version equality when 'packaging' is missing: '1.0' equals '1.0.0'; other forms compare as text."""
    pinned_numbers = release_numbers(pinned)
    installed_numbers = release_numbers(installed)
    if pinned_numbers is None or installed_numbers is None:
        return pinned == installed
    return pinned_numbers == installed_numbers


def release_prefix_matches(prefix: str, installed: str) -> bool | None:
    """Whether '1.0' is the start of '1.0.5' (or of '1', read as 1.0); None when either is not plain numbers."""
    if not RELEASE_PATTERN.match(prefix) or not RELEASE_PATTERN.match(installed):
        return None
    prefix_numbers = [int(part) for part in prefix.split(".")]
    installed_numbers = [int(part) for part in installed.split(".")]
    while len(installed_numbers) < len(prefix_numbers):
        installed_numbers.append(0)
    return installed_numbers[: len(prefix_numbers)] == prefix_numbers


def allows_without_packaging(specifier: str, version: str) -> bool | None:
    """Specifier check when 'packaging' is missing: an exact pin '==X' or a prefix '==X.*' alone, else None."""
    pinned = exact_pin_version(specifier)
    if pinned is not None:
        return same_version_without_packaging(pinned, version)
    if specifier.startswith("==") and specifier.endswith(".*") and "," not in specifier:
        return release_prefix_matches(specifier[len("==") : -len(".*")], version)
    return None


def specifier_allows(specifier: str, version: str) -> bool | None:
    """True/False when the specifier can be evaluated, None when it cannot.

    Uses 'packaging' when available; without it, only exact pins and '==X.*' prefixes are checked.
    """
    if not specifier:
        return True
    if specifier.startswith("@"):
        return None
    try:
        from packaging.specifiers import InvalidSpecifier, SpecifierSet
        from packaging.version import InvalidVersion, Version
    except ImportError:
        return allows_without_packaging(specifier, version)
    try:
        return Version(version) in SpecifierSet(specifier)
    except (InvalidSpecifier, InvalidVersion):
        return None


def env_python_version(python_interpreter: Any) -> str | None:
    """'3.10' for the interpreter PYTHON310; None for any other value (custom interpreter, missing)."""
    interpreter_match = INTERPRETER_PATTERN.match(str(python_interpreter or ""))
    if interpreter_match is None:
        return None
    return f"{interpreter_match.group('major')}.{interpreter_match.group('minor')}"


def marker_applies(marker: str, python_version: str | None) -> bool | None:
    """Whether a requirement's environment marker holds for the code env; None when it cannot be told.

    python_version is the env's ('3.10', see env_python_version) and the platform is Linux.
    None without 'packaging', without python_version, or for a marker on a variable DSS does not record
    (NODE_ONLY_MARKER_PATTERN): the values of the machine running this module would be a guess.
    """
    if not marker:
        return True
    if python_version is None or NODE_ONLY_MARKER_PATTERN.search(marker):
        return None
    try:
        from packaging.markers import InvalidMarker, Marker, UndefinedComparison, UndefinedEnvironmentName
    except ImportError:
        return None

    environment = dict(LINUX_MARKER_ENVIRONMENT)
    environment["python_version"] = python_version
    try:
        return Marker(marker).evaluate(environment)
    except (InvalidMarker, UndefinedComparison, UndefinedEnvironmentName):
        return None


def version_sort_key(version: Any) -> tuple[int, Any]:
    """Sort key for versions: numeric with 'packaging', text otherwise; missing versions first."""
    if not isinstance(version, str) or not version:
        return (0, "")
    try:
        from packaging.version import InvalidVersion, Version
    except ImportError:
        return (2, version)
    try:
        return (1, Version(version))
    except InvalidVersion:
        return (2, version)


# ---------------------------------------------------------------------------
# Building rows from a code env definition
# ---------------------------------------------------------------------------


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
    """One decoded DSS permission entry: who, and which rights. Its keys are permissions dataset columns."""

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
    """Compact text for the configs DataFrame: 'group:use+update+manage; user:use'."""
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
    """One row of the configs DataFrame for a code env (or one version of it on an Automation node).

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
    """Rows of the permissions DataFrame: owner, 'everyone' if usable by all, then each group or user.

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
    """Rows of the packages DataFrame: every package requested and/or installed in this env (version)."""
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


@dataclass
class InventoryRows:
    """Row lists accumulated while reading code envs, turned into DataFrames at the end."""

    packages: list[Row] = field(default_factory=list)
    configs: list[Row] = field(default_factory=list)
    permissions: list[Row] = field(default_factory=list)
    nodes: list[Row] = field(default_factory=list)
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

    def add_rows(self, other: InventoryRows) -> None:
        """Append every row of another InventoryRows (one code env read on its own)."""
        self.packages.extend(other.packages)
        self.configs.extend(other.configs)
        self.permissions.extend(other.permissions)
        self.nodes.extend(other.nodes)
        self.errors.extend(other.errors)


# ---------------------------------------------------------------------------
# DataFrames: one code env, all code envs
# ---------------------------------------------------------------------------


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


class Banner(TypedDict):
    """One step banner of a build log."""

    title: str  # 'install packages', 'list packages'...
    actor: str  # login of a user, or 'api:<key id>' for an API key
    server_time: datetime  # naive, in the node's own time zone


def parse_banners(log_text: str, log_name: str) -> list[Banner]:
    """Step banners of a build log, in log order.

    Raises:
        ValueError: The log has no step banner in the format DSS writes (BANNER_PATTERN).
    """
    banners: list[Banner] = []
    for match in BANNER_PATTERN.finditer(log_text):
        actor = match.group("actor")
        if match.group("actor_kind") == "api":
            actor = "api:" + actor
        banners.append(
            {
                "title": match.group("title").strip(),
                "actor": actor,
                "server_time": datetime.strptime(match.group("time"), BANNER_TIME_FORMAT),
            }
        )
    if not banners:
        raise ValueError(f"No step banner found in {log_name}: not a build log DSS wrote")
    return banners


def build_outcome(banners: list[Banner]) -> str:
    """Outcome of the latest build (see the BUILD_OUTCOME_* constants), from its log's banners.

    A failed install stops before DSS lists the installed packages. pip's 'ERROR:' lines are not used: pip also
    prints them in some successful installs.
    """
    install_seen = False
    listed_after_last_install = False
    for banner in banners:
        if banner["title"] == STEP_INSTALL_PACKAGES:
            install_seen = True
            listed_after_last_install = False
        elif banner["title"] == STEP_LIST_PACKAGES and install_seen:
            listed_after_last_install = True
    if listed_after_last_install:
        return BUILD_OUTCOME_SUCCESS
    return BUILD_OUTCOME_FAILED


def node_time_zone_offset(banners: list[Banner], last_write: pd.Timestamp | None) -> timedelta | None:
    """What to add to a banner time to get UTC; None when it cannot be told.

    last_write is the UTC time list_logs() gives for the log the banners come from: its last banner was written
    a fraction of a second before. A daylight saving change between two banners is not seen.
    """
    if last_write is None:
        return None
    gap_seconds = (last_write.to_pydatetime() - banners[-1]["server_time"]).total_seconds()
    offset_seconds = round(gap_seconds / TIME_ZONE_STEP_SECONDS) * TIME_ZONE_STEP_SECONDS
    if abs(gap_seconds - offset_seconds) > TIME_ZONE_TOLERANCE_SECONDS:
        return None
    return timedelta(seconds=offset_seconds)


def last_rebuild_date(banners: list[Banner], offset: timedelta | None) -> pd.Timestamp | None:
    """UTC time of the last rebuild's first step; None when the env was never rebuilt or the offset is unknown."""
    rebuild_server_time = None
    for banner in banners:
        if banner["title"] == STEP_CLEAR_ENVIRONMENT:
            rebuild_server_time = banner["server_time"]
    if rebuild_server_time is None or offset is None:
        return None
    return pd.Timestamp(rebuild_server_time + offset)


def logged_requirements(update_log: str) -> list[str] | None:
    """Lines of the list the latest attempt of the update log installed; None when no attempt logged a list."""
    marker_end = update_log.rfind(REQUIREMENTS_MARKER)
    if marker_end < 0:
        return None
    after_marker = update_log[marker_end + len(REQUIREMENTS_MARKER) :]
    # A requirement line never starts with '*': the first one that does opens the next banner
    logged_list = re.split(r"^\*", after_marker, maxsplit=1, flags=re.MULTILINE)[0]
    return clean_lines(logged_list)


def spec_changed_since_build(raw_env: Payload, latest_log: str, latest_log_name: str) -> bool | None:
    """Whether the env's requested and mandatory lists differ from what its latest build attempt installed.

    Comments, blank lines and line order don't count. The creation build installs only the mandatory list, so an
    env built once has changed as soon as it requests a package. None when the update log names no list.
    """
    requested = clean_lines(raw_env.get("specPackageList"))
    if latest_log_name == CREATE_LOG_NAME:
        return bool(requested)
    installed = logged_requirements(latest_log)
    if installed is None:
        return None
    expected = requested + clean_lines(raw_env.get("mandatoryPackageList"))
    return sorted(expected) != sorted(installed)


def empty_build_columns() -> Row:
    """The build columns of configs, all unknown."""
    return {column: None for column in BUILD_COLUMNS}


def read_build_columns(code_env: Any, raw_env: Payload) -> Row:
    """Build columns of an env's configs rows, read from its log list and its latest build log.

    The latest build log is the update log when there is one (updates and rebuilds), else the creation log.
    An env with neither (one DSS never built) keeps every build column empty.
    """
    build_log_times: dict[str, pd.Timestamp | None] = {}
    for entry in code_env.list_logs():
        if entry.get("name") in (CREATE_LOG_NAME, UPDATE_LOG_NAME):
            build_log_times[entry["name"]] = utc_timestamp(entry.get("lastModified"))
    columns = empty_build_columns()
    if not build_log_times:
        return columns

    known_times = [log_time for log_time in build_log_times.values() if log_time is not None]
    if known_times:
        columns["last_build_date"] = max(known_times)
    if UPDATE_LOG_NAME in build_log_times:
        latest_log_name = UPDATE_LOG_NAME
    else:
        latest_log_name = CREATE_LOG_NAME
    latest_log = code_env.get_log(latest_log_name)
    banners = parse_banners(latest_log, latest_log_name)
    columns["last_build_by"] = banners[-1]["actor"]  # every step of a build has the same actor
    columns["last_build_outcome"] = build_outcome(banners)
    offset = node_time_zone_offset(banners, build_log_times[latest_log_name])
    columns["last_rebuild_date"] = last_rebuild_date(banners, offset)
    columns["spec_changed_since_build"] = spec_changed_since_build(raw_env, latest_log, latest_log_name)
    return columns


def has_readable_build_logs(env_lang: Any, raw_env: Payload) -> bool:
    """Whether the build columns are read from the env's logs: Python envs with the Design definition shape only.

    The definition of an Automation-node env holds its versions under one of VERSION_BLOCK_KEYS (see
    split_versions); its log names, like those of R envs, are not verified.
    """
    if env_lang != PYTHON_LANG:
        return False
    return not any(raw_env.get(key) for key in VERSION_BLOCK_KEYS)


def read_env_rows(client: Any, node_label: str, summary: Payload, include_raw_desc: bool) -> InventoryRows:
    """Read one code env (named by its list_code_envs() entry) and build all its rows.

    A build log that cannot be read or recognised leaves the build columns empty and adds an errors row.
    Otherwise raises whatever the DSS client or the row builders raise: the callers decide the failure scope.
    """
    code_env = client.get_code_env(summary.get("envLang"), summary.get("envName"))
    raw_env = code_env.get_settings().get_raw()
    rows = InventoryRows()
    rows.add_code_env(node_label, summary, raw_env, include_raw_desc)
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


# ---------------------------------------------------------------------------
# Optional views built from the packages DataFrame
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Outputs: DSS datasets, CSV and Excel files (local directory or managed folder)
# ---------------------------------------------------------------------------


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
