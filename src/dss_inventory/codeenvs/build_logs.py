"""Build columns of the codeenv_configs table, read from a code env's build logs (ADR 0003).

The log text is not a documented format: a log that holds no step banner raises, and the caller turns that into an
error row.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Protocol, TypedDict

import pandas as pd

from dss_inventory.codeenvs.requirements import clean_lines
from dss_inventory.inventory import Payload, Row, Settings, utc_timestamp

# Last columns of codeenv_configs, read from the env's build logs, not its definition (set by read_build_columns).
BUILD_COLUMNS = (
    "last_build_date",
    "last_build_by",
    "last_build_outcome",
    "last_rebuild_date",
    "spec_changed_since_build",
)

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

# Outcome of an env's latest build attempt (last_build_outcome column of codeenv_configs), set by build_outcome:
#   SUCCESS  DSS listed the installed packages after the last package install of the latest build log
#   FAILED   the last package install stopped before DSS listed the installed packages, or none was reached
BUILD_OUTCOME_SUCCESS = "SUCCESS"
BUILD_OUTCOME_FAILED = "FAILED"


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


class CodeEnvHandle(Protocol):
    """The calls made on a code env handle (client.get_code_env(lang, name)): its definition and its logs."""

    def get_settings(self) -> Settings:
        """The env's settings: get_raw() is its definition."""
        ...

    def list_logs(self) -> list[Payload]:
        """The env's logs: name, lastModified (epoch ms, UTC), totalSize..."""
        ...

    def get_log(self, log_name: str) -> str:
        """The whole text of one log."""
        ...


def read_build_columns(code_env: CodeEnvHandle, raw_env: Payload) -> Row:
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
