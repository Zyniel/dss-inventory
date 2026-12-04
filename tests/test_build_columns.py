"""Creation, build and rebuild columns of codeenv_configs (.scratch/codeenv-build-dates/spec.md).

Fixtures are real snapshots of a DSS 13.4.4 Design node (tests/fixtures/dss-13.4.4/, see tests/fakes.py):
    test-codeenv-created  created, never updated: only its creation log
    test-codeenv-probed   then updated, rebuilt, updated with a missing package (failed), updated again
    cdp-analytics-39      built from the UI: a failed update (a pasted title line), then a successful one
"""

from __future__ import annotations

import io
import re
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
import pytest

import dss_inventory as inv
from dss_inventory import codeenvs
from dss_inventory.codeenvs import build_logs
from fakes import FakeClient, FakeFolder


def config_of(inventory: inv.Inventory, env_name: str) -> dict[str, Any]:
    """The single codeenv_configs row of an env, as a dict."""
    configs = inventory["codeenv_configs"]
    selected = configs[configs["env_name"] == env_name]
    assert len(selected) == 1, f"{len(selected)} configs rows for {env_name}"
    return dict(selected.iloc[0])


def fixture_client(case: str) -> tuple[FakeClient, str]:
    """A client holding only the fixture env of a case, and the env's name."""
    client = FakeClient()
    client.envs.clear()
    env_name = client.add_fixture_env(case)
    return client, env_name


def read_config(client: FakeClient, env_name: str) -> dict[str, Any]:
    """The codeenv_configs row of an env, read by the code env area."""
    return config_of(inv.CodeEnvs().read(client, "design-dev"), env_name)


def read_fixture_env(case: str) -> dict[str, Any]:
    """The configs row of a fixture env, read on a client holding only that env."""
    client, env_name = fixture_client(case)
    return read_config(client, env_name)


def drop_last_attempt(client: FakeClient, env_name: str) -> None:
    """Cut the update log before its last attempt: DSS only appends to it, so this is the log as it stood then."""
    log_files = client.log_files[("PYTHON", env_name)]
    update_log = log_files[build_logs.UPDATE_LOG_NAME]
    log_files[build_logs.UPDATE_LOG_NAME] = update_log[: update_log.rindex(b"Installing from Pip requirements:")]


def test_creation_columns_come_from_the_creation_tag() -> None:
    config = read_fixture_env("test-codeenv-created")
    assert config["created_date"] == pd.Timestamp("2026-12-03 15:03:19.815")
    assert config["created_by"] == "admin"


def test_last_build_date_is_the_latest_build_log_write() -> None:
    # Only the creation log: the creation build is the latest build
    assert read_fixture_env("test-codeenv-created")["last_build_date"] == pd.Timestamp("2026-12-03 15:03:31.325")
    # The update log was last written by the update that restored the list, after the failed one
    assert read_fixture_env("test-codeenv-probed")["last_build_date"] == pd.Timestamp("2026-12-04 10:35:45.991")


def shift_banner_times(client: FakeClient, env_name: str, delta: timedelta) -> None:
    """Move every banner time of the update log, as on a node whose clock is not on UTC (log list times stay UTC)."""
    banner_time = re.compile(rb"(\* <AC:[^>]+> at )(\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2}\.\d{3})")

    def shifted(match: re.Match[bytes]) -> bytes:
        moved = datetime.strptime(match.group(2).decode(), "%Y/%m/%d %H:%M:%S.%f") + delta
        return match.group(1) + moved.strftime("%Y/%m/%d %H:%M:%S.%f")[:-3].encode()

    log_files = client.log_files[("PYTHON", env_name)]
    log_files[build_logs.UPDATE_LOG_NAME] = banner_time.sub(shifted, log_files[build_logs.UPDATE_LOG_NAME])


# The probe's rebuild started with its 'clear environment' step at 10:35:33.600, on a node whose clock is on UTC
PROBE_REBUILD = pd.Timestamp("2026-12-04 10:35:33.600")


def test_last_rebuild_date_is_the_last_clear_environment_step() -> None:
    assert read_fixture_env("test-codeenv-probed")["last_rebuild_date"] == PROBE_REBUILD


def test_env_never_rebuilt_has_no_rebuild_date() -> None:
    assert pd.isna(read_fixture_env("test-codeenv-created")["last_rebuild_date"])
    assert pd.isna(read_fixture_env("cdp-analytics-39")["last_rebuild_date"])


@pytest.mark.parametrize("hours_ahead", [1, 2, -5])
def test_rebuild_date_is_utc_whatever_the_node_time_zone(hours_ahead: int) -> None:
    client, env_name = fixture_client("test-codeenv-probed")
    shift_banner_times(client, env_name, timedelta(hours=hours_ahead))
    assert read_config(client, env_name)["last_rebuild_date"] == PROBE_REBUILD


def test_rebuild_date_stays_empty_when_the_time_zone_cannot_be_told() -> None:
    # Banners 7 minutes off the log list times: no time zone offset explains that gap
    client, env_name = fixture_client("test-codeenv-probed")
    shift_banner_times(client, env_name, timedelta(minutes=7))
    config = read_config(client, env_name)
    assert pd.isna(config["last_rebuild_date"])
    assert config["last_build_outcome"] == codeenvs.BUILD_OUTCOME_SUCCESS  # the other build columns are still read


def test_last_build_by_names_a_user_or_an_api_key() -> None:
    assert read_fixture_env("cdp-analytics-39")["last_build_by"] == "admin"  # built from the UI
    assert read_fixture_env("test-codeenv-created")["last_build_by"] == "admin"
    # The probe ran through the public API: the key's id (replaced in the fixture), never its secret
    assert read_fixture_env("test-codeenv-probed")["last_build_by"] == "api:probekey00000000"


def test_outcome_of_a_successful_creation_and_update() -> None:
    assert read_fixture_env("test-codeenv-created")["last_build_outcome"] == codeenvs.BUILD_OUTCOME_SUCCESS
    assert read_fixture_env("test-codeenv-probed")["last_build_outcome"] == codeenvs.BUILD_OUTCOME_SUCCESS
    assert read_fixture_env("cdp-analytics-39")["last_build_outcome"] == codeenvs.BUILD_OUTCOME_SUCCESS


def test_outcome_of_a_failed_update() -> None:
    # test-codeenv: the update with a package that does not exist (ERR_CODEENV_UPDATE_FAILED)
    client, env_name = fixture_client("test-codeenv-probed")
    drop_last_attempt(client, env_name)
    assert read_config(client, env_name)["last_build_outcome"] == codeenvs.BUILD_OUTCOME_FAILED
    # cdp-analytics-39: the first update from the UI, with a title line pasted into the list
    client, env_name = fixture_client("cdp-analytics-39")
    drop_last_attempt(client, env_name)
    assert read_config(client, env_name)["last_build_outcome"] == codeenvs.BUILD_OUTCOME_FAILED


def definition_of(client: FakeClient, env_name: str) -> dict[str, Any]:
    """The raw definition the fake client serves for a Python env, to change it as a save would."""
    raw = client.envs[("PYTHON", env_name)]
    assert raw is not None
    return raw


def spec_changed(client: FakeClient, env_name: str) -> bool | None:
    """The spec_changed_since_build value of an env, as a Python bool (pandas may hand back a numpy one)."""
    value = read_config(client, env_name)["spec_changed_since_build"]
    return None if pd.isna(value) else bool(value)


def test_spec_unchanged_since_build() -> None:
    # Each fixture's requested list is the one its latest build installed (none for the creation-only env)
    for case in ("test-codeenv-created", "test-codeenv-probed", "cdp-analytics-39"):
        assert spec_changed(*fixture_client(case)) is False, case


def test_comment_or_order_change_is_not_a_spec_change() -> None:
    client, env_name = fixture_client("cdp-analytics-39")
    definition = definition_of(client, env_name)
    commented = definition["specPackageList"].replace("\npyarrow\n", "\npyarrow  # columnar storage\n")
    definition["specPackageList"] = "\n".join(["# reviewed in December", *reversed(commented.splitlines())])
    assert spec_changed(client, env_name) is False


def test_added_requirement_is_a_spec_change() -> None:
    client, env_name = fixture_client("test-codeenv-probed")
    definition_of(client, env_name)["specPackageList"] = "six\n"  # saved, not built
    assert spec_changed(client, env_name) is True


def test_changed_mandatory_list_is_a_spec_change() -> None:
    # A new core package set or Jupyter support changes the list DSS adds to the requested one
    client, env_name = fixture_client("cdp-analytics-39")
    definition = definition_of(client, env_name)
    definition["mandatoryPackageList"] = definition["mandatoryPackageList"].replace(
        "pandas>=2.2,<2.3", "pandas>=1.3,<1.4"
    )
    assert spec_changed(client, env_name) is True


def test_env_only_created_has_a_spec_change_once_it_requests_packages() -> None:
    # The creation build installs only the mandatory packages: any requested line is not installed yet
    client, env_name = fixture_client("test-codeenv-created")
    definition_of(client, env_name)["specPackageList"] = "# nothing yet\n\nsix\n"
    assert spec_changed(client, env_name) is True


LOG_COLUMNS = [
    "last_build_date",
    "last_build_by",
    "last_build_outcome",
    "last_rebuild_date",
    "spec_changed_since_build",
]


def errors_of(inventory: inv.Inventory, env_names: list[str]) -> list[str]:
    """Messages of the inventory_errors rows naming one of these envs (the default fake client has a 403 env)."""
    errors = inventory["inventory_errors"]
    named_envs = errors["object"].str.split("/", n=1).str[1]  # object is 'PYTHON/<env name>'
    return list(errors.loc[named_envs.isin(env_names), "error"])


def give_logs(client: FakeClient, lang: str, env_name: str, case: str) -> None:
    """Give an env of the fake client the build logs of a fixture env."""
    fixture = FakeClient()
    fixture_name = fixture.add_fixture_env(case)
    client.logs[(lang, env_name)] = fixture.logs[("PYTHON", fixture_name)]
    client.log_files[(lang, env_name)] = fixture.log_files[("PYTHON", fixture_name)]


def test_only_design_python_envs_have_their_logs_read() -> None:
    # Automation-shaped and R envs: log names and formats not verified, so their logs are never asked for
    client = FakeClient()
    not_read = [
        ("PYTHON", "auto_versioned"),
        ("PYTHON", "auto_single"),
        ("PYTHON", "plugin_geo_managed"),
        ("R", "r_env"),
    ]
    for lang, env_name in not_read:
        give_logs(client, lang, env_name, "test-codeenv-probed")
    inventory = inv.CodeEnvs(languages=["PYTHON", "R"]).read(client, "automation-dev")
    asked = {env_name for _, env_name in client.log_calls}
    assert asked.isdisjoint(env_name for _, env_name in not_read)
    all_configs = inventory["codeenv_configs"]
    configs = all_configs[all_configs["env_name"].isin([env_name for _, env_name in not_read])]
    assert len(configs) >= len(not_read)
    assert configs[LOG_COLUMNS].isna().all().all()
    assert not errors_of(inventory, [env_name for _, env_name in not_read])


def test_creation_columns_of_an_automation_env() -> None:
    # Where an Automation node keeps the creation tag is not verified: looked up in the version, then the env
    client = FakeClient()
    raw = client.envs[("PYTHON", "auto_single")]
    assert raw is not None
    raw["currentVersion"]["desc"]["creationTag"] = {
        "lastModifiedOn": 1796083200000,  # 2026-12-01 00:00 UTC: 1767225600 s (2026-01-01) + 334 days
        "lastModifiedBy": {"login": "deployer"},
    }
    config = config_of(inv.CodeEnvs().read(client, "automation-dev"), "auto_single")
    assert config["created_date"] == pd.Timestamp("2026-12-01 00:00:00")
    assert config["created_by"] == "deployer"


def test_env_with_no_build_log_has_empty_log_columns_and_no_error() -> None:
    # never_built: a Design env DSS never built, so its log list has no build log
    client = FakeClient()
    client.logs[("PYTHON", "never_built")] = [{"name": "someOther.log", "lastModified": 1795100000000}]
    inventory = inv.CodeEnvs().read(client, "design-dev")
    assert pd.isna(pd.Series(config_of(inventory, "never_built"))[LOG_COLUMNS]).all()
    assert not errors_of(inventory, ["never_built"])


LOG_ERROR = "Cannot read the build logs (build columns left empty): "


def assert_rows_kept_with_empty_log_columns(inventory: inv.Inventory, env_name: str) -> None:
    """The env keeps its configs row (creation columns included) and its packages rows; the log columns are empty."""
    config = pd.Series(config_of(inventory, env_name))
    assert config[LOG_COLUMNS].isna().all()
    assert config["created_by"] == "admin"
    assert (inventory["codeenv_packages"]["env_name"] == env_name).any()


@pytest.mark.parametrize(
    ("failing_call", "error", "message"),
    [
        ("list_logs", ConnectionError("Max retries exceeded"), "ConnectionError: Max retries exceeded"),
        ("get_log", PermissionError("403 Forbidden"), "PermissionError: 403 Forbidden"),
    ],
)
def test_unreadable_log_keeps_the_env_and_adds_an_error_row(failing_call: str, error: Exception, message: str) -> None:
    client, env_name = fixture_client("test-codeenv-probed")
    errors = client.list_logs_errors if failing_call == "list_logs" else client.get_log_errors
    errors[("PYTHON", env_name)] = error
    inventory = inv.CodeEnvs().read(client, "design-dev")
    assert_rows_kept_with_empty_log_columns(inventory, env_name)
    assert errors_of(inventory, [env_name]) == [LOG_ERROR + message]


def test_log_with_no_banner_keeps_the_env_and_adds_an_error_row() -> None:
    client, env_name = fixture_client("test-codeenv-probed")
    client.log_files[("PYTHON", env_name)][build_logs.UPDATE_LOG_NAME] = b"Collecting six\nSuccessfully installed six\n"
    inventory = inv.CodeEnvs().read(client, "design-dev")
    assert_rows_kept_with_empty_log_columns(inventory, env_name)
    assert errors_of(inventory, [env_name]) == [
        LOG_ERROR + f"ValueError: No step banner found in {build_logs.UPDATE_LOG_NAME}: not a build log DSS wrote"
    ]


def test_one_env_read_gets_the_same_columns_and_reports_log_errors() -> None:
    client, env_name = fixture_client("cdp-analytics-39")
    all_envs = inv.CodeEnvs().read(client, "design-dev")
    one_env = codeenvs.read_one(client, env_name, node_label="design-dev")
    assert list(one_env["codeenv_configs"].columns) == list(all_envs["codeenv_configs"].columns)
    assert config_of(one_env, env_name) == config_of(all_envs, env_name)

    client.get_log_errors[("PYTHON", env_name)] = PermissionError("403 Forbidden")
    one_env = codeenvs.read_one(client, env_name, node_label="design-dev")  # does not raise
    assert pd.Series(config_of(one_env, env_name))[LOG_COLUMNS].isna().all()
    assert errors_of(one_env, [env_name]) == [LOG_ERROR + "PermissionError: 403 Forbidden"]


DATE_COLUMNS = ["created_date", "last_build_date", "last_rebuild_date"]


def date_dtypes(configs: pd.DataFrame) -> list[str]:
    """dtype names of the date columns of a configs DataFrame."""
    return [str(configs[column].dtype) for column in DATE_COLUMNS]


def test_date_columns_stay_dates_when_empty() -> None:
    naive_dates = ["datetime64[ns]"] * len(DATE_COLUMNS)
    # The default fake envs have no creation tag and no build log: every date is missing
    no_dates = inv.CodeEnvs().read(FakeClient(), "design-dev")
    assert no_dates["codeenv_configs"][DATE_COLUMNS].isna().all().all()
    assert date_dtypes(no_dates["codeenv_configs"]) == naive_dates
    assert date_dtypes(codeenvs.CONFIGS_TABLE.frame([])) == naive_dates  # no row at all
    with_dates = inv.CodeEnvs().read(fixture_client("test-codeenv-probed")[0], "design-dev")
    failed = inv.Inventory.from_error("down", inv.CodeEnvs(), "unreachable")
    merged = inv.Inventory.concat([no_dates, with_dates, failed])
    assert date_dtypes(merged["codeenv_configs"]) == naive_dates
    assert date_dtypes(inv.Inventory.concat([failed])["codeenv_configs"]) == naive_dates  # empty parts only


def test_excel_workbook_holds_the_dates() -> None:
    client, env_name = fixture_client("test-codeenv-probed")
    client.envs[("PYTHON", "never_built")] = FakeClient().envs[("PYTHON", "never_built")]  # every date missing
    folder = FakeFolder()
    written = inv.write_excel(inv.CodeEnvs().read(client, "design-dev"), folder)
    configs = pd.read_excel(io.BytesIO(folder.files[written]), sheet_name="codeenv_configs")
    probed = configs[configs["env_name"] == env_name].iloc[0]
    assert probed["last_rebuild_date"] == PROBE_REBUILD
    assert configs.loc[configs["env_name"] == "never_built", DATE_COLUMNS].isna().all().all()
