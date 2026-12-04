"""Parsing of requested package lines (requirements, conda spec) and installed ones (pip freeze).

Pure functions over strings, with no pandas: versions and environment markers are checked with 'packaging' when it
is available.
"""

from __future__ import annotations

import re
from typing import Any, Final, Literal, TypedDict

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

# Install source of a package (install_source column of codeenv_packages), set by parse_installed_line:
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
