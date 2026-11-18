import os

import pytest


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """Cada teste corre num estado limpo (ledger + sentinel.sqlite) em tmp_path."""
    monkeypatch.setenv("SENTINEL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("SENTINEL_TRACES_DIR", str(tmp_path / "traces"))
    from sentinel import config

    monkeypatch.setattr(config, "TRACES_DIR", tmp_path / "traces")
    from sentinel.state.reset import reset

    reset("base")
    yield
    os.environ.pop("SENTINEL_DATE", None)
    from sentinel import clock

    clock._today = None


@pytest.fixture
def snap():
    from datetime import date

    from sentinel.portfolio_io.load import build_snapshot

    def _make(sid: str = "base", d: str = "2026-11-24"):
        return build_snapshot(sid, date.fromisoformat(d))

    return _make
