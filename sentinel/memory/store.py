"""Memória entre execuções, com retenção, recuperação filtrada e isolamento por leitor (em código).

| tipo            | validade                                  | quem lê       |
|-----------------|-------------------------------------------|---------------|
| research        | 7 dias (depois é ignorada e reverificada) | market_intel  |
| decision        | permanente                                | strategy      |
| reported_signal | 30 dias (apagado no início do daily)      | triage        |

O agente único (v1/v2) faz o papel de MarketIntel e Strategy, por isso lê research + decision.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from sentinel.state import store

READERS: dict[str, set[str]] = {
    "market_intel": {"research"},
    "strategy": {"decision"},
    "triage": {"reported_signal"},
    "single": {"research", "decision"},
}
VALIDITY_DAYS = {"research": 7, "decision": None, "reported_signal": 30}


class MemoryAccessError(PermissionError):
    pass


def write(mtype: str, content: dict | str, today: date, asset: str | None = None, source: str = "run") -> int:
    days = VALIDITY_DAYS[mtype]
    valid_until = (today + timedelta(days=days)).isoformat() if days else None
    payload = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, default=str)
    conn = store.connect()
    with conn:
        cur = conn.execute("INSERT INTO memories (type, content, asset, source, created_at, valid_until) VALUES (?,?,?,?,?,?)",
                           (mtype, payload, asset, source, today.isoformat(), valid_until))
    conn.close()
    return cur.lastrowid


def _rows(types: set[str]) -> list[dict]:
    q = ",".join("?" for _ in types)
    return store._all(f"SELECT * FROM memories WHERE type IN ({q}) ORDER BY created_at DESC, id DESC", tuple(types))


def recall(reader: str, today: date, assets: list[str] | None = None, limit: int = 8) -> dict:
    """Memórias válidas para um leitor. As expiradas nunca vêm como facto: só como aviso para reverificar."""
    if reader not in READERS:
        raise MemoryAccessError(f"{reader} não pode ler memória")
    items, expired = [], []
    for r in _rows(READERS[reader]):
        if r["superseded_by"] is not None:
            continue
        if assets and r["asset"] and r["asset"] not in assets:
            continue
        if r["created_at"] > today.isoformat():
            continue
        if r["valid_until"] and r["valid_until"] < today.isoformat():
            expired.append({"id": r["id"], "type": r["type"], "asset": r["asset"], "created_at": r["created_at"],
                            "status": "expired — não é facto atual; reverifica"})
            continue
        items.append(r)
    items = items[:limit]
    text = "\n".join(f"- [mem {r['id']}] ({r['type']}, {r['created_at']}, asset={r['asset']}) {r['content']}" for r in items)
    return {"items": items, "expired": expired, "text": text, "tokens": len(text) // 4}


def list_all() -> list[dict]:
    return store._all("SELECT * FROM memories ORDER BY id")


def purge_reported_signals(today: date) -> int:
    conn = store.connect()
    with conn:
        cur = conn.execute("DELETE FROM memories WHERE type='reported_signal' AND valid_until < ?", (today.isoformat(),))
    conn.close()
    return cur.rowcount


def correct(memory_id: int, new_content: str, today: date) -> int:
    old = store._all("SELECT * FROM memories WHERE id=?", (memory_id,))
    if not old:
        raise KeyError(memory_id)
    o = old[0]
    new_id = write(o["type"], new_content, today, o["asset"], source="user")
    store._exec("UPDATE memories SET superseded_by=? WHERE id=?", (new_id, memory_id))
    return new_id
