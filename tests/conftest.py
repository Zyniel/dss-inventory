"""Shared fixtures. `src` and `tests` are on sys.path through pytest's pythonpath setting."""

from __future__ import annotations

import pytest

import codeenv_inventory as cei
from fakes import FakeClient


@pytest.fixture
def frames() -> cei.CodeEnvFrames:
    return cei.get_all_code_env_frames(FakeClient(), node_label="design-test", verbose=False)
