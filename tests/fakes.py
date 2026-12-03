"""Fake DSS objects for the tests: a client with representative code env definitions, and a managed folder.

The definitions mimic DSS 13.2 `get_settings().get_raw()` payloads:
Design-node envs, Automation envs (versioned, single version), a plugin env,
an env the caller cannot read, and an R env.
"""

from __future__ import annotations

from typing import Any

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
    def __init__(self, raw: dict[str, Any] | None) -> None:
        self.raw = raw

    def get_settings(self) -> FakeSettings:
        if self.raw is None:
            raise PermissionError("403 Forbidden: missing 'Manage all code envs'")
        return FakeSettings(self.raw)


class FakeClient:
    """Mimics list_code_envs() and get_code_env(lang, name).get_settings().get_raw()."""

    def __init__(self) -> None:
        # Set to an exception to make list_code_envs() fail, as when the node is down or the key is wrong.
        self.list_error: Exception | None = None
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
        return FakeCodeEnv(self.envs[(lang, name)])


class FakeFolder:
    """Mimics dataiku.Folder.upload_data(path, data)."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    def upload_data(self, path: str, data: bytes) -> None:
        self.files[path] = data
