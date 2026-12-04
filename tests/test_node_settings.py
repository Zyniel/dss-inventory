"""Tests of scripts/node_settings.py: the workstation tools take the node URL and API key from a single source."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "node_settings.py"


def load_node_settings() -> ModuleType:
    """Load the helper from scripts/, which is not a package."""
    spec = importlib.util.spec_from_file_location("node_settings", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


node_settings = load_node_settings()


@pytest.fixture
def default_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the default .env at a temporary file (not created) and clear both names from the environment."""
    file_path = tmp_path / ".env"
    monkeypatch.setattr(node_settings, "DEFAULT_ENV_FILE", file_path)
    monkeypatch.delenv("DKU_DSS_URL", raising=False)
    monkeypatch.delenv("DKU_API_KEY", raising=False)
    return file_path


def test_settings_file_lines_are_parsed(tmp_path: Path) -> None:
    file_path = tmp_path / ".env.node"
    file_path.write_text(
        "# a comment\n\nDKU_DSS_URL = \"http://localhost:10000\"\nDKU_API_KEY=abc=def\nOTHER = 'quoted'\n",
        encoding="utf-8",
    )

    values = node_settings.parse_env_file(file_path)

    assert values == {"DKU_DSS_URL": "http://localhost:10000", "DKU_API_KEY": "abc=def", "OTHER": "quoted"}


def test_bad_line_is_named_by_its_number_only(tmp_path: Path) -> None:
    file_path = tmp_path / ".env.node"
    file_path.write_text("DKU_DSS_URL=http://localhost\nsecret-key-without-name\n", encoding="utf-8")

    with pytest.raises(node_settings.SettingsError, match="line 2") as caught:
        node_settings.parse_env_file(file_path)
    assert "secret-key-without-name" not in str(caught.value)


def test_env_file_option_wins_over_the_environment(
    tmp_path: Path, default_env_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DKU_DSS_URL", "http://from-environment")
    monkeypatch.setenv("DKU_API_KEY", "environment-key")
    file_path = tmp_path / ".env.node"
    file_path.write_text("DKU_DSS_URL=http://from-file\nDKU_API_KEY=file-key\n", encoding="utf-8")

    assert node_settings.read_node_settings(str(file_path)) == ("http://from-file", "file-key")


def test_environment_is_not_completed_from_dot_env(default_env_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Mixing sources could send the .env node's key to another node
    default_env_file.write_text("DKU_DSS_URL=http://dot-env\nDKU_API_KEY=dot-env-key\n", encoding="utf-8")
    monkeypatch.setenv("DKU_DSS_URL", "http://from-environment")

    with pytest.raises(node_settings.SettingsError, match="DKU_API_KEY missing from the environment"):
        node_settings.read_node_settings(None)


def test_dot_env_is_read_when_the_environment_sets_neither(default_env_file: Path) -> None:
    default_env_file.write_text('DKU_DSS_URL = "http://dot-env"\nDKU_API_KEY = "dot-env-key"\n', encoding="utf-8")

    assert node_settings.read_node_settings(None) == ("http://dot-env", "dot-env-key")


def test_no_source_fails(default_env_file: Path) -> None:
    with pytest.raises(node_settings.SettingsError, match="Set DKU_DSS_URL and DKU_API_KEY"):
        node_settings.read_node_settings(None)


def test_missing_env_file_fails(tmp_path: Path, default_env_file: Path) -> None:
    with pytest.raises(node_settings.SettingsError, match="Cannot read the settings file"):
        node_settings.read_node_settings(str(tmp_path / ".env.absent"))
