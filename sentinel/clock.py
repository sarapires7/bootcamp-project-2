"""Clock injetado. É o único sítio que conhece o "hoje" do sistema.

Nenhum outro módulo pode chamar o relógio do sistema para saber a data:
o teste `tests/test_no_wallclock.py` procura essas chamadas.
`wall_timestamp()` existe só para metadados (nomes de ficheiros de resultados
e latência) e nunca decide nada no domínio.
"""

from __future__ import annotations

import os
import time
from datetime import date, timedelta

_today: date | None = None


def set_today(value: date | str) -> date:
    global _today
    _today = value if isinstance(value, date) else date.fromisoformat(value)
    os.environ["SENTINEL_DATE"] = _today.isoformat()
    return _today


def today() -> date:
    if _today is not None:
        return _today
    env = os.environ.get("SENTINEL_DATE")
    if env:
        return date.fromisoformat(env)
    raise RuntimeError("Clock sem data: usa --date ou set_today().")


def is_set() -> bool:
    return _today is not None or bool(os.environ.get("SENTINEL_DATE"))


def plus_days(days: int, base: date | None = None) -> date:
    return (base or today()) + timedelta(days=days)


def wall_timestamp() -> str:
    """Só para metadados (ex.: nome do ficheiro de resultados)."""
    return time.strftime("%Y%m%dT%H%M%S")


def perf() -> float:
    return time.perf_counter()
