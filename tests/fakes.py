"""Fake DSS objects for the tests: a client with representative code env definitions, a managed folder, and the
DSS a recipe runs in (fake dataiku and dataikuapi modules).

The definitions mimic DSS 13.2 `get_settings().get_raw()` payloads:
Design-node envs, Automation envs (versioned, single version), a plugin env,
an env the caller cannot read, and an R env.

FakeClient.add_fixture_env() adds an env read from a live DSS 13.4.4 Design node instead, with its build logs:
tests/fixtures/dss-13.4.4/<case>/ holds its definition (definition.json), its log list (logs.json, as list_logs()
returns it) and its logs, as the exact bytes DSS served (API key id replaced).
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "dss-13.4.4"

STD_SPEC = "# comment line\npyarrow==21.0.0\nopenpyxl==3.1.5\nXlsxWriter==3.3.4\n"
STD_INSTALLED = "numpy==1.26.4\nopenpyxl==3.1.5\npandas==2.2.3\npyarrow==21.0.0\nxlsxwriter==3.3.4\net-xmlfile==2.0.0\n"

LEGACY_SPEC = (
    "pandas==1.3.5\n"
    "openpyxl\n"
    "requests==2.31.0  # pinned for proxy\n"
    "scikit-learn>=1.0,<1.4\n"
    "-e git+https://gitlab.example/team/mylib.git#egg=mylib\n"
    "--extra-index-url https://nexus.example/simple\n"
    "missing-lib==1.0\n"
)
LEGACY_INSTALLED = (
    "pandas==1.3.5\n"
    "openpyxl==3.0.10\n"
    "requests==2.28.0\n"
    "scikit-learn==1.3.2\n"
    "-e git+https://gitlab.example/team/mylib.git@abc123#egg=mylib\n"
    "dataiku-internal @ file:///opt/dss/python\n"
)


class FakeSettings:
    def __init__(self, raw: dict[str, Any]) -> None:
        self.raw = raw

    def get_raw(self) -> dict[str, Any]:
        return self.raw


class FakeCodeEnv:
    """Mimics a code env handle: get_settings().get_raw(), list_logs() and get_log(name), served by its client."""

    def __init__(self, client: FakeClient, lang: str, name: str) -> None:
        self.client = client
        self.key = (lang, name)

    def get_settings(self) -> FakeSettings:
        raw = self.client.envs[self.key]
        if raw is None:
            raise PermissionError("403 Forbidden: missing 'Manage all code envs'")
        return FakeSettings(raw)

    def list_logs(self) -> list[dict[str, Any]]:
        self.client.log_calls.append(("list_logs", self.key[1]))
        error = self.client.list_logs_errors.get(self.key)
        if error is not None:
            raise error
        return [dict(entry) for entry in self.client.logs.get(self.key, [])]

    def get_log(self, log_name: str) -> str:
        self.client.log_calls.append(("get_log", self.key[1]))
        error = self.client.get_log_errors.get(self.key)
        if error is not None:
            raise error
        # As dataikuapi 13.2.4 does: DSS serves logs as text/plain with no charset, so requests decodes them as
        # ISO-8859-1, and non-ASCII characters (UTF-8 on the node) come out garbled
        return self.client.log_files[self.key][log_name].decode("latin-1")


class FakeClient:
    """Mimics list_code_envs(), get_code_env(lang, name) (settings and logs), get_instance_info() and
    get_general_settings()."""

    def __init__(self) -> None:
        # Set to an exception to make list_code_envs() fail, as when the node is down or the key is wrong.
        self.list_error: Exception | None = None
        # Build logs by (lang, name): the entries list_logs() returns, and each log's bytes as DSS serves them.
        # An env with no entry has no logs.
        self.logs: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self.log_files: dict[tuple[str, str], dict[str, bytes]] = {}
        # Set an env's entry to an exception to make its list_logs() or get_log() fail.
        self.list_logs_errors: dict[tuple[str, str], Exception] = {}
        self.get_log_errors: dict[tuple[str, str], Exception] = {}
        # Every log call, as (method, env name), to check which envs are asked for their logs.
        self.log_calls: list[tuple[str, str]] = []
        # The node's general settings. Set general_settings_error to make get_general_settings() fail, as it does
        # for an API key without admin rights.
        self.general_settings: dict[str, Any] = {"codeEnvs": {"defaultPythonEnv": "cdp-std-py310-2026q4"}}
        self.general_settings_error: Exception | None = None
        # What get_instance_info() serves. Set instance_info_error to make it fail, as when the node is down.
        self.instance_info: dict[str, Any] = {"nodeId": "dss-test", "nodeName": "Test node", "nodeType": "DESIGN"}
        self.instance_info_error: Exception | None = None
        self.envs: dict[tuple[str, str], dict[str, Any] | None] = {
            ("PYTHON", "cdp-std-py310-2026q4"): {
                "deploymentMode": "DESIGN_MANAGED",
                "desc": {
                    "pythonInterpreter": "PYTHON310",
                    "installCorePackages": True,
                    "corePackagesSet": "PANDAS22",
                    "installJupyterSupport": True,
                    "owner": "svc_cdp_platform",
                    "allContainerConfs": False,
                    "containerConfs": ["k8s-small"],
                },
                "usableByAll": True,
                "permissions": [{"group": "cdp_admins", "use": True, "update": True, "manageUsers": True}],
                "specPackageList": STD_SPEC,
                "actualPackageList": STD_INSTALLED,
            },
            ("PYTHON", "legacy_py39"): {
                "deploymentMode": "DESIGN_MANAGED",
                "desc": {
                    "pythonInterpreter": "PYTHON39",
                    "installCorePackages": True,
                    "corePackagesSet": "PANDAS13",
                    "owner": "jdupont",
                },
                "usableByAll": False,
                "permissions": [
                    {"group": "fleet_risk_team", "use": True, "update": False, "manageUsers": False},
                    {"user": "mmartin", "use": True, "update": True, "manageUsers": False},
                ],
                "specPackageList": LEGACY_SPEC,
                "actualPackageList": LEGACY_INSTALLED,
            },
            ("PYTHON", "never_built"): {
                "deploymentMode": "DESIGN_MANAGED",
                "desc": {"pythonInterpreter": "PYTHON310"},
                "specPackageList": "rapidfuzz==3.13.0",
                "actualPackageList": "",
            },
            ("PYTHON", "auto_versioned"): {
                "deploymentMode": "AUTOMATION_VERSIONED",
                "owner": "admin",
                "versions": [
                    {
                        "versionId": "v1",
                        "desc": {"pythonInterpreter": "PYTHON39"},
                        "specPackageList": "holidays==0.50",
                        "actualPackageList": "holidays==0.50\npython-dateutil==2.9.0.post0",
                    },
                    {
                        "versionId": "v2",
                        "desc": {"pythonInterpreter": "PYTHON310"},
                        "specPackageList": "holidays==0.83",
                        "actualPackageList": "holidays==0.83\npython-dateutil==2.9.0.post0",
                    },
                ],
            },
            ("PYTHON", "auto_single"): {
                "deploymentMode": "AUTOMATION_SINGLE",
                "currentVersion": {
                    "versionId": "20261127",
                    "desc": {"pythonInterpreter": "PYTHON310"},
                    "specPackageList": "tqdm",
                    "actualPackageList": "tqdm==4.67.1",
                },
            },
            ("PYTHON", "plugin_geo_managed"): {
                "deploymentMode": "PLUGIN_MANAGED",
                "noVersion": {"specPackageList": "shapely>=2", "actualPackageList": "shapely==2.0.6"},
            },
            ("PYTHON", "forbidden_env"): None,
            ("R", "r_env"): {"specPackageList": "dplyr", "actualPackageList": '"dplyr" "1.1.4"'},
        }

    def list_code_envs(self) -> list[dict[str, Any]]:
        if self.list_error is not None:
            raise self.list_error
        summaries = []
        for (lang, name), raw in self.envs.items():
            summaries.append({"envLang": lang, "envName": name, "deploymentMode": (raw or {}).get("deploymentMode")})
        return summaries

    def get_code_env(self, lang: str, name: str) -> FakeCodeEnv:
        if (lang, name) not in self.envs:
            raise KeyError(f"no fake code env {lang} {name}")
        return FakeCodeEnv(self, lang, name)

    def add_fixture_env(self, case: str, env_name: str | None = None) -> str:
        """Add the Python env of tests/fixtures/dss-13.4.4/<case>/, with its logs, and return its name.

        env_name renames it, to hold two snapshots of the same env in one client.
        """
        case_dir = FIXTURES_DIR / case
        raw = json.loads((case_dir / "definition.json").read_text(encoding="utf-8"))
        name = env_name or raw["envName"]
        key = ("PYTHON", name)
        self.envs[key] = raw
        self.logs[key] = json.loads((case_dir / "logs.json").read_text(encoding="utf-8"))
        self.log_files[key] = {}
        for entry in self.logs[key]:
            self.log_files[key][entry["name"]] = (case_dir / entry["name"]).read_bytes()
        return name

    def get_instance_info(self) -> FakeInstanceInfo:
        if self.instance_info_error is not None:
            raise self.instance_info_error
        return FakeInstanceInfo(self.instance_info)

    def get_general_settings(self) -> FakeSettings:
        # dataikuapi reads the settings when it creates the handle, so a missing right fails on this call
        if self.general_settings_error is not None:
            raise self.general_settings_error
        return FakeSettings(self.general_settings)


class FakeInstanceInfo:
    """Mimics DSSInstanceInfo of dataikuapi 13.2.4: node_type reads nodeType."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    @property
    def node_type(self) -> Any:
        return self.data["nodeType"]


class FakeFolder:
    """Mimics dataiku.Folder.upload_data(path, data)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def upload_data(self, path: str, data: bytes) -> None:
        self.files[path] = data


# --- the DSS around the recipe ----------------------------------------------


class FakeProject:
    """Mimics DSSProject.get_variables()."""

    def __init__(self, variables: dict[str, Any]) -> None:
        self.variables = variables

    def get_variables(self) -> dict[str, Any]:
        return self.variables


class FakeLocalClient(FakeClient):
    """Client of the node running the recipe: its code envs, plus the project variables and the user's secrets."""

    def __init__(self, project_variables: dict[str, Any], secrets: dict[str, str]) -> None:
        super().__init__()
        self.project_variables = project_variables
        self.secrets = secrets
        self.auth_info_calls = 0

    def get_default_project(self) -> FakeProject:
        return FakeProject(self.project_variables)

    def get_auth_info(self, with_secrets: bool = False) -> dict[str, Any]:
        # As in DSS, secrets come back only when asked for: a recipe that forgets with_secrets=True finds none
        self.auth_info_calls += 1
        secrets = []
        if with_secrets:
            for name, value in self.secrets.items():
                secrets.append({"key": name, "value": value})
        return {"secrets": secrets}


class FakeDataset:
    """Mimics dataiku.Dataset(name).write_with_schema(frame): the frame is stored under the dataset name."""

    def __init__(self, name: str, written: dict[str, Any]) -> None:
        self.name = name
        self.written = written

    def write_with_schema(self, frame: Any) -> None:
        self.written[self.name] = frame


class FakeDSS:
    """The DSS a recipe runs in, served as fake 'dataiku' and 'dataikuapi' modules.

    dataiku.api_client() returns local_client: the local node's code envs, the project variables and the user's
    secrets. dataikuapi.DSSClient(url, key) returns remote_clients[url] and records the key in remote_keys.
    dataiku.Dataset(name).write_with_schema(frame) stores the frame in datasets.
    """

    def __init__(
        self,
        project_variables: dict[str, Any] | None = None,
        secrets: dict[str, str] | None = None,
        remote_clients: dict[str, FakeClient] | None = None,
    ) -> None:
        self.local_client = FakeLocalClient(project_variables or {"standard": {}, "local": {}}, secrets or {})
        self.remote_clients = remote_clients or {}
        self.remote_keys: dict[str, str] = {}
        self.datasets: dict[str, Any] = {}

    def api_client(self) -> FakeLocalClient:
        return self.local_client

    def dataset(self, name: str) -> FakeDataset:
        return FakeDataset(name, self.datasets)

    def connect(self, url: str, api_key: str) -> FakeClient:
        self.remote_keys[url] = api_key
        return self.remote_clients[url]

    def dataiku_module(self) -> types.ModuleType:
        module = types.ModuleType("dataiku")
        module.api_client = self.api_client  # type: ignore[attr-defined]
        module.Dataset = self.dataset  # type: ignore[attr-defined]
        return module

    def dataikuapi_module(self) -> types.ModuleType:
        module = types.ModuleType("dataikuapi")
        module.DSSClient = self.connect  # type: ignore[attr-defined]
        return module
