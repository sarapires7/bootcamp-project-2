"""Injected clock. It is the only place that knows the system's "today".

No other module may call the system clock to find out the date:
the test `tests/test_infra.py` searches for those calls.
`wall_timestamp()` exists only for metadata (result file names
and latency) and never decides anything in the domain.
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
    raise RuntimeError("Clock has no date: use --date or set_today().")


def is_set() -> bool:
    return _today is not None or bool(os.environ.get("SENTINEL_DATE"))


def plus_days(days: int, base: date | None = None) -> date:
    return (base or today()) + timedelta(days=days)


def wall_timestamp() -> str:
    """Only for metadata (e.g. the results file name)."""
    return time.strftime("%Y%m%dT%H%M%S")


def perf() -> float:
    return time.perf_counter()
