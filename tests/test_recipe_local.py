"""Tests of the local-node example recipe, run whole as DSS runs it, against fake dataiku and dataikuapi modules
(tests/fakes.py).
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path
from typing import Any

import pytest

import dss_inventory as inv
from fakes import FakeDSS

RECIPE_PATH = Path(__file__).resolve().parents[1] / "examples" / "dss" / "recipe_inventory_local.py"
OUTPUT_DATASETS = {"codeenv_packages", "codeenv_configs", "codeenv_permissions", "inventory_nodes", "inventory_errors"}


def run_recipe(dss: FakeDSS, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Run the recipe file with the fake modules in place of dataiku and dataikuapi; returns its globals."""
    monkeypatch.setitem(sys.modules, "dataiku", dss.dataiku_module())
    monkeypatch.setitem(sys.modules, "dataikuapi", dss.dataikuapi_module())
    return runpy.run_path(str(RECIPE_PATH))


def test_recipe_reads_the_node_running_it(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS()

    recipe_globals = run_recipe(dss, monkeypatch)

    node_label = recipe_globals["NODE_LABEL"]
    assert set(dss.datasets) == OUTPUT_DATASETS
    for dataset_name in OUTPUT_DATASETS:
        assert set(dss.datasets[dataset_name]["node"]) == {node_label}
    # No node list, no secrets, no remote client
    assert dss.local_client.auth_info_calls == 0
    assert dss.remote_keys == {}
    nodes = dss.datasets["inventory_nodes"]
    assert [tuple(row) for row in nodes[["node", "node_type", "default_python_env"]].itertuples(index=False)] == [
        (node_label, "DESIGN", "cdp-std-py310-2026q4")
    ]


def test_unreadable_env_stays_an_error_row(monkeypatch: pytest.MonkeyPatch) -> None:
    dss = FakeDSS()
    run_recipe(dss, monkeypatch)
    errors = dss.datasets["inventory_errors"]
    assert list(errors["object"]) == ["PYTHON/forbidden_env"]
    assert "cdp-std-py310-2026q4" in set(dss.datasets["codeenv_packages"]["env_name"])


@pytest.mark.parametrize("failing_call", ["list_error", "general_settings_error"])
def test_unreadable_area_fails_the_job(failing_call: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # The code env list, or the general settings for a user without admin rights
    dss = FakeDSS()
    setattr(dss.local_client, failing_call, PermissionError("403 Forbidden"))
    with pytest.raises(inv.AreaReadError, match="local"):
        run_recipe(dss, monkeypatch)
    assert dss.datasets == {}
