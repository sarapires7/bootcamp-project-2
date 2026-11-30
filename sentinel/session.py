"""Local session: active scenario and last simulated date (state/session.json)."""

from __future__ import annotations

import json

from sentinel import clock, config


def _path():
    return config.state_dir() / "session.json"


def load() -> dict:
    p = _path()
    return json.loads(p.read_text()) if p.is_file() else {"scenario": "base", "today": None}


def save(**changes) -> dict:
    data = load()
    data.update({k: v for k, v in changes.items() if v is not None})
    _path().write_text(json.dumps(data, indent=1))
    return data


def activate(scenario: str | None, date_str: str | None) -> tuple[str, str]:
    """Resolves scenario and date (flags > session > scenario default) and sets the Clock."""
    from sentinel import data as data_mod

    sess = load()
    sid = scenario or sess.get("scenario") or "base"
    if not (config.SCENARIOS_DIR / sid).is_dir():
        raise ValueError(f"Unknown scenario: {sid}")
    d = date_str or (sess.get("today") if not scenario or scenario == sess.get("scenario") else None) or data_mod.scenario_days(sid)["default_date"]
    clock.set_today(d)
    import os

    os.environ["SENTINEL_SCENARIO"] = sid
    save(scenario=sid, today=d)
    return sid, d
