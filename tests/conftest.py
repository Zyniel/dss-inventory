"""Shared fixtures. `src` and `tests` are on sys.path through pytest's pythonpath setting."""

from __future__ import annotations

import pytest

import dss_inventory as inv
from fakes import FakeClient


@pytest.fixture
def inventory() -> inv.Inventory:
    """Both areas of the fake Design node, as the examples read a node."""
    return inv.read_node(FakeClient(), "design-test", [inv.Node(), inv.CodeEnvs()])
