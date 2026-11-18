"""`sentinel reset`: recria o estado inicial (ledger, base de dados do Sentinel, faults disparadas)."""

from __future__ import annotations

import json
import shutil

from sentinel import config, session
from sentinel.execution import ledger


def reset(scenario: str = "base") -> dict:
    sdir = config.state_dir()
    for name in ("sentinel.sqlite", "broker.sqlite", "faults_fired.json", "session.json", "portfolio_imported.json"):
        p = sdir / name
        if p.exists():
            p.unlink()
    portfolio = json.loads((config.DATA_DIR / "portfolio.json").read_text())
    ledger.seed(portfolio["positions"])
    from sentinel.state import store

    store.init()
    session.save(scenario=scenario, today=None)
    return {"positions": len(portfolio["positions"]), "scenario": scenario}


def wipe_traces() -> None:
    if config.TRACES_DIR.exists():
        for p in config.TRACES_DIR.glob("*.jsonl"):
            p.unlink()
    shutil.os.makedirs(config.TRACES_DIR, exist_ok=True)
