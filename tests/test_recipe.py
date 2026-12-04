"""Tests of the DSS recipe, run whole as DSS runs it, against fake dataiku and dataikuapi modules (tests/fakes.py).

The recipe owns the node list (docs/adr/0002), so these tests also cover read_node_list and its checks.
"""

from __future__ import annotations

import re
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

import dss_inventory as inv
from fakes import FakeClient, FakeDSS

RECIPE_PATH = Path(__file__).resolve().parents[1] / "dss" / "recipe_codeenv_inventory.py"
NODE_LIST_VARIABLE = "codeenv_inventory_nodes"
OUTPUT_DATASETS = {"codeenv_packages", "codeenv_configs", "codeenv_permissions", "inventory_nodes", "inventory_errors"}
DESIGN_NODE = {"label": "design-test", "url": None, "secret": None}
AUTOMATION_NODE = {"label": "automation-test", "url": "https://automation-test.example:11200", "secret": "DSS_KEY_AUTO"}


def node_list(nodes: Any, local_nodes: Any = None) -> dict[str, Any]:
    """project.get_variables() output holding the node list as a standard variable, and as a local one if given."""
    variables: dict[str, Any] = {"standard": {NODE_LIST_VARIABLE: nodes}, "local": {}}
    if local_nodes is not None:
        variables["local"][NODE_LIST_VARIABLE] = local_nodes
    return variables


def run_recipe(dss: FakeDSS, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Run the recipe file with the fake modules in place of dataiku and dataikuapi; returns its globals."""
    monkeypatch.setitem(sys.modules, "dataiku", dss.dataiku_module())
    monkeypatch.setitem(sys.modules, "dataikuapi", dss.dataikuapi_module())
    return runpy.run_path(str(RECIPE_PATH))


def run_recipe_expecting_node_list_error(dss: FakeDSS, monkeypatch: pytest.MonkeyPatch) -> ValueError:
    """Run the recipe, expecting it to fail with its NodeListError before any dataset is written."""
    with pytest.raises(ValueError) as caught:
        run_recipe(dss, monkeypatch)
    assert type(caught.value).__name__ == "NodeListError"
    # A recipe error, not one of the module's (docs/adr/0002)
    assert not isinstance(caught.value, inv.InventoryError)
    assert dss.datasets == {}
    return caught.value


# --- a run over several nodes -----------------------------------------------


def test_recipe_reads_every_node(monkeypatch: pytest.MonkeyPatch) -> None:
    unreachable_node = {
        "label": "automation-prod",
        "url": "https://automation-prod.example:11200",
        "secret": "DSS_KEY_PROD",
    }
    node_down = FakeClient()
    node_down.list_error = ConnectionError("Max retries exceeded")
    node_down.general_settings_error = ConnectionError("Max retries exceeded")
    node_down.instance_info_error = ConnectionError("Max retries exceeded")
    dss = FakeDSS(
        node_list([DESIGN_NODE, AUTOMATION_NODE, unreachable_node]),
        secrets={"DSS_KEY_AUTO": "key-auto", "DSS_KEY_PROD": "key-prod"},
        remote_clients={AUTOMATION_NODE["url"]: FakeClient(), unreachable_node["url"]: node_down},
    )

    recipe_globals = run_recipe(dss, monkeypatch)

    assert [(node.label, node.is_remote, node.secret) for node in recipe_globals["nodes"]] == [
        ("design-test", False, None),
        ("automation-test", True, "DSS_KEY_AUTO"),
        ("automation-prod", True, "DSS_KEY_PROD"),
    ]
    assert dss.remote_keys == {AUTOMATION_NODE["url"]: "key-auto", unreachable_node["url"]: "key-prod"}
    assert set(dss.datasets) == OUTPUT_DATASETS
    assert set(dss.datasets["codeenv_packages"]["node"]) == {"design-test", "automation-test"}
    errors = dss.datasets["inventory_errors"]
    prod_errors = errors[errors["node"] == "automation-prod"]
    # One row per area: each area raises AreaReadError and the recipe records it, then reads the next one
    assert [tuple(row) for row in prod_errors[["area", "object"]].itertuples(index=False)] == [
        ("node", None),
        ("codeenvs", None),
    ]
    assert prod_errors.iloc[0]["error"].startswith("AreaReadError: Node 'automation-prod', area node")
    assert prod_errors.iloc[1]["error"].startswith("AreaReadError: Node 'automation-prod', area codeenvs")
    # One nodes row per listed node, the unreachable one included
    nodes = dss.datasets["inventory_nodes"]
    assert [tuple(row) for row in nodes[["node", "node_type", "default_python_env"]].itertuples(index=False)] == [
        ("design-test", "DESIGN", "cdp-std-py310-2026q4"),
        ("automation-test", "DESIGN", "cdp-std-py310-2026q4"),
        ("automation-prod", None, None),
    ]


def test_node_without_admin_rights_keeps_its_code_envs(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS(node_list([DESIGN_NODE]))
    dss.local_client.general_settings_error = PermissionError("403 Forbidden: admin rights required")
    run_recipe(dss, monkeypatch)
    errors = dss.datasets["inventory_errors"]
    assert list(errors["area"]) == ["node", "codeenvs"]  # the node area, then the 403 env of the fake client
    assert "cdp-std-py310-2026q4" in set(dss.datasets["codeenv_packages"]["env_name"])


def test_local_node_alone_reads_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS(node_list([DESIGN_NODE]))
    run_recipe(dss, monkeypatch)
    assert dss.local_client.auth_info_calls == 0
    assert set(dss.datasets["codeenv_packages"]["node"]) == {"design-test"}


def test_missing_user_secret_fails_the_job(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS(node_list([DESIGN_NODE, AUTOMATION_NODE]), remote_clients={AUTOMATION_NODE["url"]: FakeClient()})
    with pytest.raises(KeyError, match="DSS_KEY_AUTO"):
        run_recipe(dss, monkeypatch)
    assert dss.datasets == {}


# --- the node list (project variable) ---------------------------------------


def test_local_node_list_overrides_standard(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS(node_list([{"label": "design-dev"}], local_nodes=[{"label": "design-test"}]))
    run_recipe(dss, monkeypatch)
    assert set(dss.datasets["codeenv_packages"]["node"]) == {"design-test"}


def test_missing_node_list_says_what_to_add(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS({"standard": {}, "local": {}})
    error = run_recipe_expecting_node_list_error(dss, monkeypatch)
    assert re.search(r"codeenv_inventory_nodes.*\"label\"", str(error))


@pytest.mark.parametrize(
    ("nodes", "message"),
    [
        ("design-dev", "must be a list"),
        ([{"url": None}], "label"),
        ([{"label": "automation-dev", "url": "https://automation-dev.example:11200"}], "automation-dev.*secret"),
        # a typo must not turn a remote node into the local one
        ([{"label": "automation-dev", "URL": "https://automation-dev.example:11200", "secret": "K"}], "URL"),
        ([{"label": "automation-dev", "secret": "DSS_KEY_AUTO"}], "automation-dev.*url"),
        ([{"label": "automation-dev", "url": "automation-dev.example:11200", "secret": "K"}], "http"),
        ([{"label": "automation-dev", "url": 11200, "secret": "K"}], "url"),
        ([{"label": "automation-dev", "url": "https://automation-dev.example:11200", "secret": ["K"]}], "secret"),
        ([{"label": "design-dev"}, {"label": "design-dev"}], "design-dev.*twice"),
    ],
)
def test_invalid_node_list_fails_the_job(nodes: Any, message: str, monkeypatch: pytest.MonkeyPatch) -> None:
    error = run_recipe_expecting_node_list_error(FakeDSS(node_list(nodes)), monkeypatch)
    assert re.search(message, str(error))
