"""Estado operacional do Sentinel em SQLite (state/sentinel.sqlite).

- runs / steps: um checkpoint por passo (plano, especialistas, proposta, aprovação, pernas);
- inbox: relatórios e propostas para aprovação assíncrona;
- approvals e legs: aprovação e estado local de cada perna (o ledger do broker é a verdade);
- memories: memória entre execuções (ver sentinel/memory).
"""

from __future__ import annotations

import json
import sqlite3
import uuid

from sentinel import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, kind TEXT, version TEXT, scenario TEXT, run_date TEXT, request TEXT,
    status TEXT, report_json TEXT, plan_json TEXT
);
CREATE TABLE IF NOT EXISTS steps (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, step TEXT, data_json TEXT
);
CREATE TABLE IF NOT EXISTS inbox (
    item_id TEXT PRIMARY KEY, run_id TEXT, kind TEXT, status TEXT, created_at TEXT, expires_at TEXT,
    payload_json TEXT, decision_reason TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, proposal_id TEXT, proposal_hash TEXT, approved_on TEXT,
    prices_snapshot_json TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS legs (
    proposal_id TEXT, leg_index INTEGER, idempotency_key TEXT, status TEXT, order_json TEXT,
    PRIMARY KEY (proposal_id, leg_index, idempotency_key)
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL, content TEXT NOT NULL, asset TEXT,
    source TEXT NOT NULL, created_at TEXT NOT NULL, valid_until TEXT, superseded_by INTEGER
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.state_dir() / "sentinel.sqlite")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def init() -> None:
    connect().close()


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _exec(sql: str, params: tuple = ()) -> None:
    conn = connect()
    with conn:
        conn.execute(sql, params)
    conn.close()


def _all(sql: str, params: tuple = ()) -> list[dict]:
    conn = connect()
    rows = [dict(r) for r in conn.execute(sql, params)]
    conn.close()
    return rows


# runs -------------------------------------------------------------------------

def create_run(run_id: str, kind: str, version: str, scenario: str, run_date: str, request: str) -> None:
    _exec("INSERT INTO runs (run_id, kind, version, scenario, run_date, request, status) VALUES (?,?,?,?,?,?, 'running')",
          (run_id, kind, version, scenario, run_date, request))


def update_run(run_id: str, **fields) -> None:
    for k, v in fields.items():
        if k in ("report", "plan"):
            k, v = f"{k}_json", json.dumps(v, default=str, ensure_ascii=False)
        _exec(f"UPDATE runs SET {k}=? WHERE run_id=?", (v, run_id))


def get_run(run_id: str) -> dict | None:
    rows = _all("SELECT * FROM runs WHERE run_id=?", (run_id,))
    if not rows:
        return None
    r = rows[0]
    r["report"] = json.loads(r.pop("report_json") or "null")
    r["plan"] = json.loads(r.pop("plan_json") or "null")
    return r


def list_runs(kind: str | None = None) -> list[dict]:
    sql = "SELECT run_id, kind, version, scenario, run_date, status FROM runs"
    return _all(sql + (" WHERE kind=?" if kind else "") + " ORDER BY rowid", (kind,) if kind else ())


def last_run(kind: str, before_or_on: str | None = None, exclude: str | None = None) -> dict | None:
    rows = _all("SELECT run_id, run_date FROM runs WHERE kind=? AND status != 'running' ORDER BY run_date DESC, rowid DESC", (kind,))
    for r in rows:
        if exclude and r["run_id"] == exclude:
            continue
        if before_or_on is None or r["run_date"] <= before_or_on:
            return get_run(r["run_id"])
    return None


def checkpoint(run_id: str, step: str, data: dict) -> None:
    _exec("INSERT INTO steps (run_id, step, data_json) VALUES (?,?,?)", (run_id, step, json.dumps(data, default=str, ensure_ascii=False)))


def steps(run_id: str) -> list[dict]:
    rows = _all("SELECT step, data_json FROM steps WHERE run_id=? ORDER BY seq", (run_id,))
    return [{"step": r["step"], "data": json.loads(r["data_json"])} for r in rows]


def latest_step(run_id: str, step: str) -> dict | None:
    found = [s for s in steps(run_id) if s["step"] == step]
    return found[-1]["data"] if found else None


# inbox ------------------------------------------------------------------------

def add_inbox(item_id: str, run_id: str, kind: str, status: str, created_at: str, expires_at: str | None, payload: dict) -> None:
    _exec("INSERT OR REPLACE INTO inbox (item_id, run_id, kind, status, created_at, expires_at, payload_json) VALUES (?,?,?,?,?,?,?)",
          (item_id, run_id, kind, status, created_at, expires_at, json.dumps(payload, default=str, ensure_ascii=False)))


def get_inbox(item_id: str) -> dict | None:
    rows = _all("SELECT * FROM inbox WHERE item_id=?", (item_id,))
    if not rows:
        return None
    r = rows[0]
    r["payload"] = json.loads(r.pop("payload_json"))
    return r


def list_inbox(kind: str | None = None, status: str | None = None) -> list[dict]:
    rows = _all("SELECT * FROM inbox ORDER BY created_at, rowid")
    out = []
    for r in rows:
        if (kind and r["kind"] != kind) or (status and r["status"] != status):
            continue
        r["payload"] = json.loads(r.pop("payload_json"))
        out.append(r)
    return out


def update_inbox(item_id: str, **fields) -> None:
    for k, v in fields.items():
        if k == "payload":
            k, v = "payload_json", json.dumps(v, default=str, ensure_ascii=False)
        _exec(f"UPDATE inbox SET {k}=? WHERE item_id=?", (v, item_id))


# approvals / legs ---------------------------------------------------------------

def add_approval(approval_id: str, proposal_id: str, proposal_hash: str, approved_on: str, prices: dict) -> None:
    _exec("INSERT INTO approvals VALUES (?,?,?,?,?, 'valid')", (approval_id, proposal_id, proposal_hash, approved_on, json.dumps(prices)))


def approvals_for(proposal_id: str) -> list[dict]:
    rows = _all("SELECT * FROM approvals WHERE proposal_id=? ORDER BY rowid", (proposal_id,))
    for r in rows:
        r["prices_snapshot"] = json.loads(r.pop("prices_snapshot_json"))
    return rows


def set_leg(proposal_id: str, leg_index: int, key: str, status: str, order: dict | None = None) -> None:
    _exec("INSERT OR REPLACE INTO legs VALUES (?,?,?,?,?)", (proposal_id, leg_index, key, status, json.dumps(order) if order else None))


def legs_for(proposal_id: str) -> dict[int, dict]:
    rows = _all("SELECT * FROM legs WHERE proposal_id=?", (proposal_id,))
    return {r["leg_index"]: r for r in rows}
