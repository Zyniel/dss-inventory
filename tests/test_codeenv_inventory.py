"""Unit tests for dss_inventory, with a fake DSS client (no DSS needed).

Run with `uv run pytest`. Fakes live in tests/fakes.py, the `inventory` fixture in tests/conftest.py.
"""

from __future__ import annotations

import io
import logging
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import dss_inventory as inv
from dss_inventory import codeenvs, outputs
from dss_inventory.codeenvs import requirements
from fakes import FakeClient, FakeFolder


def one_row(frame: pd.DataFrame, env_name: str, package: str, version_id: str = "") -> dict[str, Any]:
    """The single packages row for env/package/version, as a dict."""
    selected = frame[
        (frame["env_name"] == env_name) & (frame["package"] == package) & (frame["version_id"] == version_id)
    ]
    assert len(selected) == 1, f"{len(selected)} rows for {env_name}/{package}@{version_id}"
    return dict(selected.iloc[0])


def records(frame: pd.DataFrame, columns: list[str]) -> list[tuple[Any, ...]]:
    """Selected columns as a list of tuples, in row order."""
    return [tuple(record) for record in frame[columns].itertuples(index=False)]


UTF8_BOM = b"\xef\xbb\xbf"


def read_csv_bytes(data: bytes) -> pd.DataFrame:
    """CSV bytes as write_csv_files writes them; reads them the same with or without a BOM."""
    return pd.read_csv(io.BytesIO(data), sep=";", encoding="utf-8-sig")


def header_line(data: bytes) -> str:
    """First line of CSV bytes decoded as plain UTF-8, so a BOM shows up as a leading '\\ufeff'."""
    return data.decode("utf-8").splitlines()[0]


def probe_packages(
    spec: str = "",
    installed: str = "",
    conda_spec: str | None = None,
    interpreter: str | None = "PYTHON310",
) -> pd.DataFrame:
    """The packages DataFrame of a fake Design env 'probe' built from the given lists."""
    client = FakeClient()
    raw: dict[str, Any] = {
        "desc": {"pythonInterpreter": interpreter},
        "specPackageList": spec,
        "actualPackageList": installed,
    }
    if conda_spec is not None:
        raw["specCondaEnvironment"] = conda_spec
    client.envs[("PYTHON", "probe")] = raw
    return codeenvs.read_one(client, "probe")["codeenv_packages"]


def probe_row(package: str, **lists: Any) -> dict[str, Any]:
    """The packages row of one package in the fake env built by probe_packages(**lists)."""
    return one_row(probe_packages(**lists), "probe", package)


# --- requested vs installed: edge cases -------------------------------------


def test_tab_before_inline_comment() -> None:
    row = probe_row("pandas", spec="pandas==2.2.3\t# core", installed="pandas==2.2.3")
    assert row["requested_spec"] == "pandas==2.2.3"
    assert row["status"] == codeenvs.STATUS_OK


@pytest.mark.parametrize(
    "url",
    [
        "https://files.example/wheels/my_pkg-1.0-py3-none-any.whl",
        "https://files.example/sdist/my-pkg-1.0.tar.gz#sha256=abc123",
    ],
)
def test_requested_archive_url_matches_by_file_name(url: str) -> None:
    row = probe_row("my-pkg", spec=url, installed=f"my-pkg @ {url}")
    assert row["is_requested"]
    assert row["status"] == codeenvs.STATUS_UNCHECKED


WHEEL_URL = "https://files.example/wheels/my_pkg-1.0-py3-none-any.whl"


@pytest.mark.parametrize(
    ("marker", "installed", "status"),
    [
        ("python_version >= '3.8'", f"my-pkg @ {WHEEL_URL}", codeenvs.STATUS_UNCHECKED),
        ("sys_platform == 'win32'", "pandas==2.2.3", codeenvs.STATUS_NOT_APPLICABLE),
    ],
)
def test_requested_url_keeps_its_marker(marker: str, installed: str, status: str) -> None:
    row = probe_row("my-pkg", spec=f"{WHEEL_URL} ; {marker}", installed=installed)
    assert row["requested_spec"] == f"{WHEEL_URL} ; {marker}"
    assert row["status"] == status


WINDOWS_ONLY = "pywin32==306 ; sys_platform == 'win32'"
BEFORE_PY311 = "tomli==2.0.1 ; python_version < '3.11'"


@pytest.mark.parametrize(
    ("package", "spec", "installed", "interpreter", "status"),
    [
        ("pywin32", WINDOWS_ONLY, "pandas==2.2.3", "PYTHON310", codeenvs.STATUS_NOT_APPLICABLE),  # DSS nodes run Linux
        ("tomli", BEFORE_PY311, "tomli==2.0.1", "PYTHON310", codeenvs.STATUS_OK),
        ("tomli", BEFORE_PY311, "pandas==2.2.3", "PYTHON311", codeenvs.STATUS_NOT_APPLICABLE),
        ("tomli", BEFORE_PY311, "pandas==2.2.3", "CUSTOM", codeenvs.STATUS_UNCHECKED),  # env Python unknown
    ],
)
def test_markers_are_evaluated_for_the_env_python(
    package: str, spec: str, installed: str, interpreter: str, status: str
) -> None:
    assert probe_row(package, spec=spec, installed=installed, interpreter=interpreter)["status"] == status


NUMPY_BY_PYTHON = "numpy==1.26.4 ; python_version >= '3.10'\nnumpy==1.24.4 ; python_version < '3.10'"


@pytest.mark.parametrize(
    ("spec", "installed", "status"),
    [
        (NUMPY_BY_PYTHON, "numpy==1.26.4", codeenvs.STATUS_UNCHECKED),  # the 1.24.4 line may not apply
        (NUMPY_BY_PYTHON, "numpy==1.25.0", codeenvs.STATUS_UNCHECKED),
        ("numpy==1.26.4\n" + NUMPY_BY_PYTHON, "numpy==1.25.0", codeenvs.STATUS_OUT_OF_SPEC),  # the plain line applies
        ("numpy==1.26.4\n" + NUMPY_BY_PYTHON, "pandas==2.2.3", codeenvs.STATUS_NOT_INSTALLED),
    ],
)
def test_a_marker_that_cannot_be_evaluated_proves_nothing(spec: str, installed: str, status: str) -> None:
    assert probe_row("numpy", spec=spec, installed=installed, interpreter="CUSTOM")["status"] == status


@pytest.mark.parametrize(
    "marker",
    [
        "platform_machine == 'x86_64'",
        "platform_release >= '5'",
        "platform_version != ''",
        "python_full_version >= '3.10.4'",
        "implementation_version >= '3.10'",
    ],
)
def test_markers_on_the_node_machine_are_not_guessed(marker: str) -> None:
    # DSS records neither the node's hardware nor its full Python version: never use the workstation's values
    row = probe_row("foo", spec=f"foo==1.0 ; {marker}", installed="pandas==2.2.3")
    assert row["status"] == codeenvs.STATUS_UNCHECKED


def test_requested_issues_leave_out_markers_that_do_not_apply() -> None:
    packages = probe_packages(spec=f"{WINDOWS_ONLY}\nmissing-lib==1.0", installed="pandas==2.2.3")
    assert list(codeenvs.requested_issues(packages)["package"]) == ["missing-lib"]


def hide_packaging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every 'import packaging...' fail, as in a DSS code env without the package."""
    for module_name in ("packaging", "packaging.specifiers", "packaging.version", "packaging.markers"):
        monkeypatch.setitem(sys.modules, module_name, None)


@pytest.mark.parametrize(
    ("spec", "installed", "status"),
    [
        ("foo==1.0", "foo==1.0.0", codeenvs.STATUS_OK),  # same release, written differently
        ("foo==1.0", "foo==1.0.1", codeenvs.STATUS_OUT_OF_SPEC),
        ("foo>=1.0", "foo==1.0.1", codeenvs.STATUS_UNCHECKED),  # ranges need packaging
        ("foo==1.0 ; sys_platform == 'win32'", "bar==1.0", codeenvs.STATUS_UNCHECKED),  # markers need packaging
        ("foo==1.0.*", "foo==1.0.5", codeenvs.STATUS_OK),  # prefix match (what a conda 'foo=1.0' becomes)
        ("foo==1.0.*", "foo==1.1", codeenvs.STATUS_OUT_OF_SPEC),
        ("foo==1.0.*", "foo==1", codeenvs.STATUS_OK),  # 1 is 1.0
    ],
)
def test_without_packaging_pins_compare_releases(
    monkeypatch: pytest.MonkeyPatch, spec: str, installed: str, status: str
) -> None:
    hide_packaging(monkeypatch)
    assert probe_row("foo", spec=spec, installed=installed)["status"] == status


def test_without_packaging_conda_pin_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    hide_packaging(monkeypatch)
    row = probe_row("numpy", conda_spec="numpy=1.26.4", installed="numpy==1.26.4")
    assert row["status"] == codeenvs.STATUS_OK


@pytest.mark.parametrize(
    ("conda_line", "status"),
    [
        ("numpy=1.26", codeenvs.STATUS_OK),  # single '=' in conda: any 1.26.x
        ("numpy=1.26.4", codeenvs.STATUS_OK),
        ("numpy=1.25", codeenvs.STATUS_OUT_OF_SPEC),
        ("conda-forge::numpy=1.26.4", codeenvs.STATUS_OK),  # channel prefix
        ("numpy=1.26.4=py310h5f9d8c6_0", codeenvs.STATUS_OK),  # name=version=build
    ],
)
def test_conda_spec_semantics(conda_line: str, status: str) -> None:
    packages = probe_packages(conda_spec=conda_line, installed="numpy==1.26.4")
    assert list(packages["package"]) == ["numpy"]
    assert one_row(packages, "probe", "numpy")["status"] == status


# --- parsing ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "package", "kind", "pinned"),
    [
        ("pandas==2.2.3", "pandas", "requirement", "2.2.3"),
        ("XlsxWriter==3.3.4", "xlsxwriter", "requirement", "3.3.4"),
        ("scikit-learn>=1.0,<1.4", "scikit-learn", "requirement", None),
        ("numpy==1.26.*", "numpy", "requirement", None),
        ("requests[socks]==2.32.3 ; python_version >= '3.9'", "requests", "requirement", "2.32.3"),
        ("mylib @ git+https://gitlab.example/mylib.git", "mylib", "url", None),
        ("-e git+https://gitlab.example/mylib.git#egg=mylib", "mylib", "editable", None),
        ("--extra-index-url https://nexus.example/simple", None, "option", None),
        ("https://files.example/pkg-1.0-py3-none-any.whl", "pkg", "url", None),
        ("git+https://gitlab.example/mylib.git", None, "url", None),
    ],
)
def test_parse_requested_line(line: str, package: str | None, kind: str, pinned: str | None) -> None:
    parsed = requirements.parse_requested_line(line)
    assert parsed["package_normalized"] == package
    assert parsed["kind"] == kind
    assert parsed["pinned_version"] == pinned


@pytest.mark.parametrize(
    ("line", "package", "version", "source"),
    [
        ("pandas==2.2.3", "pandas", "2.2.3", "pypi"),
        ("python-dateutil==2.9.0.post0", "python-dateutil", "2.9.0.post0", "pypi"),
        ("dataiku-internal @ file:///opt/dss/python", "dataiku-internal", None, "local"),
        ("-e git+https://gitlab.example/x.git@abc#egg=my_lib", "my-lib", None, "editable"),
        ('"dplyr" "1.1.4"', "dplyr", "1.1.4", "other"),
    ],
)
def test_parse_installed_line(line: str, package: str, version: str | None, source: str) -> None:
    parsed = requirements.parse_installed_line(line)
    assert parsed["package_normalized"] == package
    assert parsed["version"] == version
    assert parsed["source"] == source


def test_clean_lines_drops_comments_and_blanks() -> None:
    text = "# header\n\npandas==2.2.3  # core\n-e git+https://x.git#egg=lib\n"
    assert requirements.clean_lines(text) == ["pandas==2.2.3", "-e git+https://x.git#egg=lib"]


def test_conda_to_pip_line() -> None:
    assert requirements.conda_to_pip_line("numpy=1.26.4") == "numpy==1.26.4.*"
    assert requirements.conda_to_pip_line("numpy>=1.2") == "numpy>=1.2"


def test_version_sort_key_handles_missing_values() -> None:
    versions = ["1.10.0", None, "1.9.2", float("nan"), "2.0.0rc1"]
    ordered = sorted(versions, key=requirements.version_sort_key)
    assert ordered[2:] == ["1.9.2", "1.10.0", "2.0.0rc1"]


# --- single code env -------------------------------------------------------


def test_single_code_env() -> None:
    inventory = codeenvs.read_one(FakeClient(), "cdp-std-py310-2026q4", node_label="design-test")
    assert set(inventory["codeenv_packages"]["env_name"]) == {"cdp-std-py310-2026q4"}
    assert len(inventory["codeenv_packages"]) == 6
    assert len(inventory["codeenv_configs"]) == 1
    assert list(inventory["codeenv_permissions"]["grantee_type"]) == ["owner", "everyone", "group"]
    assert inventory["inventory_errors"].empty
    assert inventory["codeenv_configs"].iloc[0]["deployment_mode"] == "DESIGN_MANAGED"


def test_single_code_env_default_node_label() -> None:
    inventory = codeenvs.read_one(FakeClient(), "auto_single")
    assert set(inventory["codeenv_packages"]["node"]) == {"local"}
    assert list(inventory["codeenv_configs"]["version_id"]) == ["20261127"]


def test_single_code_env_raises_read_error_with_context() -> None:
    with pytest.raises(inv.CodeEnvReadError, match=r"design-test.*PYTHON.*forbidden_env") as caught:
        codeenvs.read_one(FakeClient(), "forbidden_env", node_label="design-test")
    assert isinstance(caught.value, inv.InventoryError)
    assert isinstance(caught.value.__cause__, PermissionError)


def test_single_code_env_raises_read_error_on_unexpected_shape() -> None:
    client = FakeClient()
    client.envs[("PYTHON", "odd_env")] = {"specPackageList": ["tqdm"]}
    with pytest.raises(inv.CodeEnvReadError, match="odd_env") as caught:
        codeenvs.read_one(client, "odd_env")
    assert isinstance(caught.value.__cause__, AttributeError)


# --- all code envs ---------------------------------------------------------


def test_one_config_row_per_env_or_version(inventory: inv.Inventory) -> None:
    keys = sorted(records(inventory["codeenv_configs"], ["env_name", "version_id"]))
    assert keys == [
        ("auto_single", "20261127"),
        ("auto_versioned", "v1"),
        ("auto_versioned", "v2"),
        ("cdp-std-py310-2026q4", ""),
        ("legacy_py39", ""),
        ("never_built", ""),
        ("plugin_geo_managed", ""),
    ]


def assert_tables_keep_their_columns(inventory: inv.Inventory) -> None:
    """Every table of the inventory has exactly the columns of its Table, in order."""
    for table in inventory.tables:
        assert list(inventory[table.name].columns) == list(table.columns), table.name


def test_tables_of_a_node(inventory: inv.Inventory) -> None:
    assert inventory.table_names == [
        "inventory_nodes",
        "codeenv_packages",
        "codeenv_configs",
        "codeenv_permissions",
        "inventory_errors",
    ]
    assert [area.name for area in inventory.areas] == ["node", "codeenvs"]
    assert_tables_keep_their_columns(inventory)


def test_unknown_table_is_rejected(inventory: inv.Inventory) -> None:
    with pytest.raises(inv.UnknownTableError, match="codeenv_matrix") as caught:
        inventory["codeenv_matrix"]
    assert isinstance(caught.value, ValueError)


def test_raw_desc_is_an_extra_last_column() -> None:
    inventory = inv.CodeEnvs(include_raw_desc=True).read(FakeClient(), "design-test")
    assert list(inventory["codeenv_configs"].columns) == [*codeenvs.CONFIGS_TABLE.columns, "raw_desc_json"]


def test_r_envs_excluded_by_default(inventory: inv.Inventory) -> None:
    assert set(inventory["codeenv_configs"]["env_lang"]) == {"PYTHON"}


def test_r_envs_included_on_request() -> None:
    inventory = inv.CodeEnvs(languages=["PYTHON", "R"]).read(FakeClient(), "design-test")
    assert one_row(inventory["codeenv_packages"], "r_env", "dplyr")["installed_version"] == "1.1.4"


def test_name_pattern_filter() -> None:
    inventory = inv.CodeEnvs(name_pattern="^auto_").read(FakeClient(), "design-test")
    assert set(inventory["codeenv_configs"]["env_name"]) == {"auto_single", "auto_versioned"}


def test_errors_do_not_stop_the_run(inventory: inv.Inventory) -> None:
    errors = inventory["inventory_errors"]
    assert records(errors, ["node", "area", "object"]) == [("design-test", "codeenvs", "PYTHON/forbidden_env")]
    assert "403" in inventory["inventory_errors"].iloc[0]["error"]


def test_progress_goes_to_the_logger(caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]) -> None:
    with caplog.at_level(logging.INFO, logger="dss_inventory"):
        inv.CodeEnvs(name_pattern="^auto_").read(FakeClient(), "design-test")
    assert [record.getMessage() for record in caplog.records] == [
        "[1/2] PYTHON auto_versioned",
        "[2/2] PYTHON auto_single",
        "design-test: 3 envs/versions, 5 package rows, 1 permission rows, 0 errors",
    ]
    assert capsys.readouterr().out == ""


def test_unlisted_code_envs_raise_area_read_error() -> None:
    client = FakeClient()
    client.list_error = ConnectionError("Max retries exceeded")
    with pytest.raises(inv.AreaReadError, match=r"automation-prod.*codeenvs.*Max retries") as caught:
        inv.read_node(client, "automation-prod", [inv.Node(), inv.CodeEnvs()])
    assert isinstance(caught.value, inv.InventoryError)
    assert isinstance(caught.value.__cause__, ConnectionError)


def test_invalid_name_pattern_fails_before_any_read() -> None:
    with pytest.raises(re.error):
        inv.CodeEnvs(name_pattern="auto_(")


UNEXPECTED_SHAPES = {
    "version_is_a_string": {
        "deploymentMode": "AUTOMATION_VERSIONED",
        "owner": "admin",
        "versions": [{"versionId": "v1", "specPackageList": "tqdm", "actualPackageList": "tqdm==4.67.1"}, "v2"],
    },
    "package_list_is_a_list": {"desc": {"owner": "admin"}, "specPackageList": ["tqdm"], "actualPackageList": ""},
    "container_confs_are_objects": {"desc": {"owner": "admin", "containerConfs": [{"name": "k8s-small"}]}},
}


@pytest.mark.parametrize(
    ("shape", "error_type"),
    [
        ("version_is_a_string", "AttributeError"),
        ("package_list_is_a_list", "AttributeError"),
        ("container_confs_are_objects", "TypeError"),
    ],
)
def test_unparseable_env_becomes_one_error_row(shape: str, error_type: str) -> None:
    client = FakeClient()
    client.envs[("PYTHON", "odd_env")] = UNEXPECTED_SHAPES[shape]
    inventory = inv.CodeEnvs().read(client, "design-test")

    errors = inventory["inventory_errors"]
    odd_errors = errors[errors["object"] == "PYTHON/odd_env"]
    assert len(odd_errors) == 1
    assert odd_errors.iloc[0]["error"].startswith(error_type)
    for table in (inventory["codeenv_packages"], inventory["codeenv_configs"], inventory["codeenv_permissions"]):
        assert "odd_env" not in set(table["env_name"])
    assert "legacy_py39" in set(inventory["codeenv_configs"]["env_name"])


def test_config_row_content(inventory: inv.Inventory) -> None:
    config = inventory["codeenv_configs"].set_index("env_name").loc["cdp-std-py310-2026q4"]
    assert config["python_interpreter"] == "PYTHON310"
    assert config["core_packages_set"] == "PANDAS22"
    assert config["env_owner"] == "svc_cdp_platform"
    assert bool(config["usable_by_all"])
    assert config["permissions_summary"] == "cdp_admins:use+update+manage"
    assert config["container_confs"] == "k8s-small"
    assert config["requested_count"] == 3
    assert config["installed_count"] == 6

    legacy = inventory["codeenv_configs"].set_index("env_name").loc["legacy_py39"]
    assert legacy["requested_options"] == "--extra-index-url https://nexus.example/simple"
    assert legacy["requested_count"] == 6
    assert not legacy["usable_by_all"]


# --- packages DataFrame ----------------------------------------------------


def test_packages_join_requested_and_installed(inventory: inv.Inventory) -> None:
    xlsxwriter = one_row(inventory["codeenv_packages"], "cdp-std-py310-2026q4", "xlsxwriter")
    assert xlsxwriter["requested_spec"] == "XlsxWriter==3.3.4"
    assert xlsxwriter["installed_version"] == "3.3.4"
    assert xlsxwriter["status"] == codeenvs.STATUS_OK

    pandas_row = one_row(inventory["codeenv_packages"], "cdp-std-py310-2026q4", "pandas")
    assert not pandas_row["is_requested"]
    assert pandas_row["installed_version"] == "2.2.3"
    assert pandas_row["status"] == codeenvs.STATUS_NOT_REQUESTED


def test_one_row_per_env_and_package(inventory: inv.Inventory) -> None:
    keys = inventory["codeenv_packages"][["node", "env_name", "version_id", "package"]]
    assert not keys.duplicated().any()


@pytest.mark.parametrize(
    ("package", "status", "installed"),
    [
        ("pandas", codeenvs.STATUS_OK, "1.3.5"),
        ("openpyxl", codeenvs.STATUS_OK, "3.0.10"),
        ("requests", codeenvs.STATUS_OUT_OF_SPEC, "2.28.0"),
        ("scikit-learn", codeenvs.STATUS_OK, "1.3.2"),
        ("mylib", codeenvs.STATUS_UNCHECKED, None),
        ("missing-lib", codeenvs.STATUS_NOT_INSTALLED, None),
        ("dataiku-internal", codeenvs.STATUS_NOT_REQUESTED, None),
    ],
)
def test_legacy_statuses(inventory: inv.Inventory, package: str, status: str, installed: str | None) -> None:
    row = one_row(inventory["codeenv_packages"], "legacy_py39", package)
    assert row["status"] == status
    assert row["installed_version"] == installed


def test_never_built_env(inventory: inv.Inventory) -> None:
    assert (
        one_row(inventory["codeenv_packages"], "never_built", "rapidfuzz")["status"]
        == codeenvs.STATUS_NO_INSTALLED_LIST
    )


def test_automation_versions_are_separate(inventory: inv.Inventory) -> None:
    v1 = one_row(inventory["codeenv_packages"], "auto_versioned", "holidays", "v1")
    v2 = one_row(inventory["codeenv_packages"], "auto_versioned", "holidays", "v2")
    assert (v1["installed_version"], v1["python_interpreter"]) == ("0.50", "PYTHON39")
    assert (v2["installed_version"], v2["python_interpreter"]) == ("0.83", "PYTHON310")
    assert one_row(inventory["codeenv_packages"], "auto_single", "tqdm", "20261127")["status"] == codeenvs.STATUS_OK
    assert one_row(inventory["codeenv_packages"], "plugin_geo_managed", "shapely")["status"] == codeenvs.STATUS_OK


# --- permissions DataFrame -------------------------------------------------


def grants(inventory: inv.Inventory, env_name: str) -> list[tuple[Any, ...]]:
    selected = inventory["codeenv_permissions"][inventory["codeenv_permissions"]["env_name"] == env_name]
    return records(selected, ["grantee_type", "grantee", "can_use", "can_update", "can_manage_users"])


def test_permissions_owner_everyone_and_groups(inventory: inv.Inventory) -> None:
    assert grants(inventory, "cdp-std-py310-2026q4") == [
        (codeenvs.GRANTEE_OWNER, "svc_cdp_platform", True, True, True),
        (codeenvs.GRANTEE_EVERYONE, "*", True, False, False),
        (codeenvs.GRANTEE_GROUP, "cdp_admins", True, True, True),
    ]


def test_permissions_user_grant_and_private_env(inventory: inv.Inventory) -> None:
    assert grants(inventory, "legacy_py39") == [
        (codeenvs.GRANTEE_OWNER, "jdupont", True, True, True),
        (codeenvs.GRANTEE_GROUP, "fleet_risk_team", True, False, False),
        (codeenvs.GRANTEE_USER, "mmartin", True, True, False),
    ]
    legacy = inventory["codeenv_permissions"][inventory["codeenv_permissions"]["env_name"] == "legacy_py39"]
    assert set(legacy["env_owner"]) == {"jdupont"}
    assert not legacy["usable_by_all"].any()


def test_permissions_one_set_per_automation_env(inventory: inv.Inventory) -> None:
    assert grants(inventory, "auto_versioned") == [(codeenvs.GRANTEE_OWNER, "admin", True, True, True)]


def test_permissions_env_without_grants_has_no_rows(inventory: inv.Inventory) -> None:
    assert grants(inventory, "plugin_geo_managed") == []
    assert "forbidden_env" not in set(inventory["codeenv_permissions"]["env_name"])


# --- node area: inventory_nodes --------------------------------------------

STD_ENV = "cdp-std-py310-2026q4"  # the node default env of FakeClient


NODE_COLUMNS = ["node", "node_type", "default_python_env"]


def test_nodes_give_the_node_type_and_default_env(inventory: inv.Inventory) -> None:
    assert records(inventory["inventory_nodes"], NODE_COLUMNS) == [("design-test", "DESIGN", STD_ENV)]
    assert inventory["inventory_errors"][inventory["inventory_errors"]["area"] == "node"].empty


@pytest.mark.parametrize(
    "general_settings",
    [{"codeEnvs": {"defaultPythonEnv": None}}, {"codeEnvs": {"defaultPythonEnv": ""}}, {"codeEnvs": {}}, {}],
    ids=["null", "empty_string", "no_default_key", "no_code_envs_key"],
)
def test_node_without_default_env_gives_the_builtin_env(general_settings: dict[str, Any]) -> None:
    client = FakeClient()
    client.general_settings = general_settings
    inventory = inv.Node().read(client, "design-test")
    assert records(inventory["inventory_nodes"], NODE_COLUMNS) == [("design-test", "DESIGN", "BUILTIN")]


def test_unreadable_node_default_env_raises_area_read_error() -> None:
    client = FakeClient()
    client.general_settings_error = PermissionError("403 Forbidden: admin rights required")
    with pytest.raises(inv.AreaReadError, match=r"design-test.*area node.*default env.*admin.*PermissionError: 403"):
        inv.Node().read(client, "design-test")
    # read_node stops at the first area that raises: the caller decides whether to read the next one
    with pytest.raises(inv.AreaReadError):
        inv.read_node(client, "design-test", [inv.Node(), inv.CodeEnvs()])


def test_unreachable_node_raises_area_read_error() -> None:
    client = FakeClient()
    client.instance_info_error = ConnectionError("Max retries exceeded")
    with pytest.raises(inv.AreaReadError, match=r"design-test.*area node.*instance info.*ConnectionError") as caught:
        inv.Node().read(client, "design-test")
    assert isinstance(caught.value.__cause__, ConnectionError)


@pytest.mark.parametrize(
    ("general_settings", "node_type"),
    [
        ({"codeEnvs": "PYTHON"}, "DESIGN"),
        ({"codeEnvs": {"defaultPythonEnv": {"envName": STD_ENV}}}, "DESIGN"),
        ({}, None),
        ({}, ""),
    ],
    ids=["code_envs_is_a_string", "default_is_an_object", "node_type_null", "node_type_empty"],
)
def test_unexpected_node_answers_raise_area_read_error(general_settings: dict[str, Any], node_type: Any) -> None:
    client = FakeClient()
    client.general_settings = general_settings
    client.instance_info["nodeType"] = node_type
    with pytest.raises(inv.AreaReadError, match="design-test") as caught:
        inv.Node().read(client, "design-test")
    assert isinstance(caught.value.__cause__, (TypeError, AttributeError))  # chained to the parse error


def test_code_env_area_does_not_read_the_node() -> None:
    client = FakeClient()
    client.general_settings_error = AssertionError("the code env area read the general settings")
    assert codeenvs.read_one(client, "legacy_py39").table_names == [
        "codeenv_packages",
        "codeenv_configs",
        "codeenv_permissions",
        "inventory_errors",
    ]
    assert "inventory_nodes" not in inv.CodeEnvs().read(client, "design-test").table_names


# --- merging nodes, failed areas and empty results ------------------------

BOTH_AREAS = [inv.Node(), inv.CodeEnvs()]


def test_concat_two_nodes_and_a_failed_node() -> None:
    design = inv.read_node(FakeClient(), "design", BOTH_AREAS)
    automation = inv.read_node(FakeClient(), "automation", BOTH_AREAS)
    failed_node = inv.Inventory.from_error("prod", inv.Node(), ConnectionError("node unreachable"))
    failed_codeenvs = inv.Inventory.from_error("prod", inv.CodeEnvs(), "not read: the node failed")
    merged = inv.Inventory.concat([design, automation, failed_node, failed_codeenvs])

    assert merged.table_names == design.table_names
    assert set(merged["codeenv_packages"]["node"]) == {"design", "automation"}
    assert len(merged["codeenv_packages"]) == 2 * len(design["codeenv_packages"])
    prod_errors = merged["inventory_errors"][merged["inventory_errors"]["node"] == "prod"]
    assert records(prod_errors, ["area", "object", "error"]) == [
        ("node", None, "ConnectionError: node unreachable"),
        ("codeenvs", None, "not read: the node failed"),
    ]
    # The failed node keeps its nodes row, its default env unknown
    assert records(merged["inventory_nodes"], NODE_COLUMNS) == [
        ("design", "DESIGN", STD_ENV),
        ("automation", "DESIGN", STD_ENV),
        ("prod", None, None),
    ]
    assert_tables_keep_their_columns(merged)


def test_from_error_keeps_the_tables_of_the_area() -> None:
    failed = inv.Inventory.from_error("prod", inv.CodeEnvs(), ConnectionError("node unreachable"))
    assert failed.table_names == ["codeenv_packages", "codeenv_configs", "codeenv_permissions", "inventory_errors"]
    assert failed["codeenv_packages"].empty
    assert_tables_keep_their_columns(failed)


def test_empty_result_keeps_every_schema() -> None:
    empty = inv.read_node(FakeClient(), "design-test", [inv.Node(), inv.CodeEnvs(name_pattern="^nothing$")])
    assert_tables_keep_their_columns(empty)
    for table_name, frame in empty.as_dict().items():
        if table_name != "inventory_nodes":
            assert frame.empty
    assert len(empty["inventory_nodes"]) == 1  # no code env matched, but the node itself was read

    nothing = inv.Inventory.concat([])
    assert nothing.table_names == ["inventory_errors"]
    assert nothing["inventory_errors"].empty
    assert_tables_keep_their_columns(nothing)


# --- views -----------------------------------------------------------------

PACKAGE_COLUMNS = list(codeenvs.PACKAGES_TABLE.columns)


def test_find_package(inventory: inv.Inventory) -> None:
    found = codeenvs.find_package(inventory["codeenv_packages"], "Pandas")
    assert list(found.columns) == PACKAGE_COLUMNS
    assert records(found, ["env_name", "installed_version"]) == [
        ("cdp-std-py310-2026q4", "2.2.3"),
        ("legacy_py39", "1.3.5"),
    ]


def test_package_matrix(inventory: inv.Inventory) -> None:
    matrix = codeenvs.package_matrix(inventory["codeenv_packages"], package_names=["holidays"])
    assert list(matrix["package"]) == ["holidays"]
    holidays_row = matrix.iloc[0]
    assert holidays_row["env_count"] == 2
    assert holidays_row["design-test/auto_versioned@v1"] == "0.50"
    assert holidays_row["design-test/auto_versioned@v2"] == "0.83"
    assert holidays_row["design-test/legacy_py39"] == ""


def test_package_matrix_shows_source_when_no_version(inventory: inv.Inventory) -> None:
    matrix = codeenvs.package_matrix(inventory["codeenv_packages"], package_names=["mylib"]).iloc[0]
    assert matrix["design-test/legacy_py39"] == "<editable>"


def test_version_spread(inventory: inv.Inventory) -> None:
    spread = codeenvs.version_spread(inventory["codeenv_packages"]).set_index("package")
    assert spread.loc["pandas", "versions"] == "2.2.3 (1) | 1.3.5 (1)"
    assert "python-dateutil" not in spread.index  # same version everywhere


def test_requested_issues(inventory: inv.Inventory) -> None:
    issues = codeenvs.requested_issues(inventory["codeenv_packages"])
    assert sorted(records(issues, ["env_name", "package", "status"])) == [
        ("legacy_py39", "missing-lib", codeenvs.STATUS_NOT_INSTALLED),
        ("legacy_py39", "mylib", codeenvs.STATUS_UNCHECKED),
        ("legacy_py39", "requests", codeenvs.STATUS_OUT_OF_SPEC),
        ("never_built", "rapidfuzz", codeenvs.STATUS_NO_INSTALLED_LIST),
    ]


def test_views_on_empty_packages() -> None:
    empty = codeenvs.PACKAGES_TABLE.frame([])
    assert codeenvs.package_matrix(empty).empty
    assert codeenvs.version_spread(empty).empty
    assert codeenvs.requested_issues(empty).empty
    assert codeenvs.find_package(empty, "pandas").empty


def test_views_of_the_code_env_area(inventory: inv.Inventory) -> None:
    views = inv.CodeEnvs().views(inventory)
    assert list(views) == ["codeenv_matrix", "codeenv_version_spread", "codeenv_requested_issues"]
    assert inv.Node().views(inventory) == {}


# --- outputs ---------------------------------------------------------------

DATASET_TABLES = ["codeenv_configs", "codeenv_packages", "codeenv_permissions", "inventory_errors", "inventory_nodes"]
VIEWS = ["codeenv_matrix", "codeenv_requested_issues", "codeenv_version_spread"]
ALL_TABLES = sorted(DATASET_TABLES + VIEWS)


def empty_inventory() -> inv.Inventory:
    """Every table of both areas, without a row."""
    return inv.Inventory.from_rows({table: [] for table in [*inv.Node.tables, *inv.CodeEnvs.tables]}, BOTH_AREAS)


def test_write_csv_files_to_local_folder(inventory: inv.Inventory, tmp_path: Path) -> None:
    written = inv.write_csv_files(inventory, tmp_path, prefix="t")
    assert sorted(Path(path).name for path in written) == [f"t_{table}.csv" for table in ALL_TABLES]
    for path in written:
        assert not Path(path).read_bytes().startswith(UTF8_BOM), f"{path} starts with a BOM"

    packages_csv = (tmp_path / "t_codeenv_packages.csv").read_bytes()
    assert header_line(packages_csv) == ";".join(PACKAGE_COLUMNS)
    assert len(read_csv_bytes(packages_csv)) == len(inventory["codeenv_packages"])


def test_write_csv_files_to_managed_folder_with_sub_path(inventory: inv.Inventory) -> None:
    folder = FakeFolder()
    written = inv.write_csv_files(inventory, folder, sub_path="/2026-12-03/", include_views=False)
    assert sorted(written) == [f"/2026-12-03/{table}.csv" for table in DATASET_TABLES]
    permissions_csv = folder.files["/2026-12-03/codeenv_permissions.csv"]
    assert header_line(permissions_csv) == ";".join(codeenvs.PERMISSIONS_TABLE.columns)  # no BOM by default
    assert len(read_csv_bytes(permissions_csv)) == len(inventory["codeenv_permissions"])


def test_include_bom_starts_every_file_with_a_bom(inventory: inv.Inventory, tmp_path: Path) -> None:
    folder = FakeFolder()
    folder_paths = inv.write_csv_files(inventory, folder, include_bom=True)
    local_paths = inv.write_csv_files(inventory, tmp_path, include_bom=True)
    assert len(folder_paths) == len(local_paths) == len(ALL_TABLES)
    for folder_path in folder_paths:
        folder_csv = folder.files[folder_path]
        assert folder_csv.startswith(UTF8_BOM), f"{folder_path} has no BOM"
        assert (tmp_path / folder_path.lstrip("/")).read_bytes() == folder_csv  # same bytes in both destinations

    packages_csv = folder.files["/codeenv_packages.csv"]
    assert header_line(packages_csv) == "\ufeff" + ";".join(PACKAGE_COLUMNS)
    assert len(read_csv_bytes(packages_csv)) == len(inventory["codeenv_packages"])


@pytest.mark.parametrize(("include_bom", "header_start"), [(False, ""), (True, "\ufeff")])
def test_empty_datasets_are_still_written(tmp_path: Path, include_bom: bool, header_start: str) -> None:
    written = inv.write_csv_files(empty_inventory(), tmp_path, include_bom=include_bom)
    assert sorted(Path(path).name for path in written) == [f"{table}.csv" for table in DATASET_TABLES]
    header = header_line((tmp_path / "inventory_errors.csv").read_bytes())
    assert header == header_start + ";".join(inv.ERRORS_TABLE.columns)


@pytest.mark.parametrize("include_bom", [False, True])
def test_csv_files_keep_non_ascii_text(tmp_path: Path, include_bom: bool) -> None:
    message = "Accès refusé au code env « std-py310 »"
    inv.write_csv_files(
        inv.Inventory.from_error("design-prod", inv.CodeEnvs(), message), tmp_path, include_bom=include_bom
    )
    errors = read_csv_bytes((tmp_path / "inventory_errors.csv").read_bytes())
    assert list(errors["error"]) == [message]


def test_write_excel_to_local_folder(inventory: inv.Inventory, tmp_path: Path) -> None:
    written = inv.write_excel(inventory, str(tmp_path), file_name="inv.xlsx", sub_path="reports")
    assert written == str(tmp_path / "reports" / "inv.xlsx")
    sheets = pd.read_excel(written, sheet_name=None)
    assert sorted(sheets) == ALL_TABLES
    assert len(sheets["codeenv_packages"]) == len(inventory["codeenv_packages"])


def test_write_excel_to_managed_folder(inventory: inv.Inventory) -> None:
    folder = FakeFolder()
    written = inv.write_excel(inventory, folder, sub_path="2026-12-03")
    assert written == "/2026-12-03/dss_inventory.xlsx"
    sheets = pd.read_excel(io.BytesIO(folder.files[written]), sheet_name=None)
    assert len(sheets["codeenv_permissions"]) == len(inventory["codeenv_permissions"])


def test_unknown_destination_is_rejected(inventory: inv.Inventory) -> None:
    with pytest.raises(TypeError, match=r"dataiku\.Folder") as caught:
        inv.write_csv_files(inventory, object())
    assert isinstance(caught.value, inv.DestinationError)
    assert isinstance(caught.value, inv.InventoryError)


def test_write_dss_datasets_rejects_views(inventory: inv.Inventory) -> None:
    with pytest.raises(ValueError, match="codeenv_matrix") as caught:
        inv.write_dss_datasets(inventory, {"codeenv_matrix": "matrix"})
    assert isinstance(caught.value, inv.UnknownTableError)
    assert isinstance(caught.value, inv.InventoryError)


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (("", "a.csv"), "a.csv"),
        (("/run/", "a.csv"), "run/a.csv"),
        (("run/2026", "/a.csv"), "run/2026/a.csv"),
    ],
)
def test_join_folder_path(parts: tuple[str, ...], expected: str) -> None:
    assert outputs.join_folder_path(*parts) == expected
