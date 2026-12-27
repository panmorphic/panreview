"""Validate installed-user configuration and process ownership."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from panreview.api.settings import load_settings
from panreview.core.errors import Conflict
from panreview.store.lock import server_lock


def test_precedence_and_relative_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = tmp_path / "config.toml"
    config.write_text('port = 5010\ndata_root = "state"\napps = ["file:app"]\n')
    monkeypatch.delenv("PANREVIEW_HOME", raising=False)
    monkeypatch.setenv("PANREVIEW_PORT", "5020")
    monkeypatch.setenv("PANREVIEW_APPS", "env:app")
    settings = load_settings({"config": str(config), "port": 5030, "apps": ["cli:app"]})
    assert settings.port == 5030
    assert settings.apps == ["cli:app"]
    assert settings.data_root == tmp_path / "state"


def test_unknown_config_key_is_rejected(tmp_path: Path) -> None:
    config = tmp_path / "config.toml"
    config.write_text("prt = 5010\n")
    with pytest.raises(ValidationError, match="prt"):
        load_settings({"config": str(config)})


def test_bad_environment_port_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PANREVIEW_PORT", "not-a-port")
    with pytest.raises(ValidationError, match="port"):
        load_settings({})


def test_server_lock_is_exclusive_and_released(tmp_path: Path) -> None:
    with server_lock(tmp_path):
        with pytest.raises(Conflict, match="Another PanReview server"):
            with server_lock(tmp_path):
                pytest.fail("second lock succeeded")
    with server_lock(tmp_path):
        pass
