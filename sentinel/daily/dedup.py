"""Deduplication with `reported_signal` memory (only triage reads this type)."""

from __future__ import annotations

import json
from datetime import date

from sentinel.memory import store as memory
from sentinel.schemas.domain import Signal


def dedup(signals: list[Signal], today: date, delta: float) -> list[Signal]:
    mem = memory.recall("triage", today, limit=1000)
    seen: dict[str, float] = {}
    for item in reversed(mem["items"]):  # most recent wins
        c = json.loads(item["content"])
        seen[f"{c['type']}:{c['asset']}"] = c["value"]
    out = []
    for s in signals:
        old = seen.get(s.key)
        if old is not None and abs(s.value - old) <= delta and s.type != "proposal_expired":
            s = s.model_copy(update={"suppressed": True, "detail": (s.detail + " | already reported with no material change").strip(" |")})
        out.append(s)
    return out


def remember(signals: list[Signal], today: date) -> None:
    for s in signals:
        if not s.suppressed:
            memory.write("reported_signal", {"type": s.type, "asset": s.asset, "value": s.value, "date": today.isoformat()},
                         today, asset=s.asset, source="run")
