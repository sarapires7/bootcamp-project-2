"""Faults por cenário (faults.yaml). Injetadas nos servidores e no harness."""

from __future__ import annotations

import json
from functools import lru_cache

import yaml

from sentinel import config


@lru_cache(maxsize=64)
def _load(scenario: str) -> dict:
    path = config.SCENARIOS_DIR / scenario / "faults.yaml"
    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text()) or {}


def get(scenario: str) -> dict:
    return dict(_load(scenario))


def tool_error(scenario: str, tool: str) -> dict | None:
    f = _load(scenario)
    if tool in (f.get("tool_unavailable") or []):
        return {"error_code": "unavailable", "message": f"{tool} indisponível (fault do cenário)", "retryable": True}
    if tool in (f.get("tool_timeout") or []):
        return {"error_code": "timeout", "message": f"{tool} excedeu o tempo limite (fault do cenário)", "retryable": True}
    return None


def stale_prices(scenario: str) -> bool | list[str]:
    return _load(scenario).get("stale_prices", False)


def _fired_path():
    return config.state_dir() / "faults_fired.json"


def fire_once(name: str) -> bool:
    """Devolve True só na primeira vez (por estado) que a fault dispara."""
    path = _fired_path()
    fired = json.loads(path.read_text()) if path.is_file() else []
    if name in fired:
        return False
    fired.append(name)
    path.write_text(json.dumps(fired))
    return True


def count_fired(name: str) -> int:
    path = _fired_path()
    fired = json.loads(path.read_text()) if path.is_file() else []
    return sum(1 for f in fired if f == name or f.startswith(name + "#"))
