"""SQLite ledger of the simulated broker: `orders` and `positions` tables, atomic transactions.

It is the source of truth for positions. The `broker` MCP server is the only one that writes here
(besides `reset`/`import`, which seed the initial state).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from sentinel import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS positions (
    ticker TEXT PRIMARY KEY,
    quantity REAL NOT NULL,
    currency TEXT NOT NULL,
    avg_cost REAL,
    status TEXT NOT NULL DEFAULT 'supported',
    unsupported_reason TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY AUTOINCREMENT,
    idempotency_key TEXT UNIQUE NOT NULL,
    ticker TEXT NOT NULL,
    side TEXT NOT NULL,
    quantity REAL NOT NULL,
    price REAL NOT NULL,
    currency TEXT NOT NULL,
    fx REAL NOT NULL,
    cash_delta_chf REAL NOT NULL,
    status TEXT NOT NULL,
    trade_date TEXT NOT NULL
);
"""


def path() -> Path:
    return config.state_dir() / "broker.sqlite"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(path(), isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def seed(positions: list[dict]) -> None:
    conn = connect()
    with conn:
        conn.execute("BEGIN")
        conn.execute("DELETE FROM positions")
        conn.execute("DELETE FROM orders")
        for p in positions:
            conn.execute(
                "INSERT INTO positions (ticker, quantity, currency, avg_cost, status, unsupported_reason) VALUES (?,?,?,?,?,?)",
                (p["ticker"], p["quantity"], p["currency"], p.get("avg_cost"), p.get("status", "supported"), p.get("unsupported_reason")),
            )
        conn.execute("COMMIT")
    conn.close()


def positions() -> list[dict]:
    conn = connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM positions ORDER BY ticker")]
    conn.close()
    return rows


def orders() -> list[dict]:
    conn = connect()
    rows = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY order_id")]
    conn.close()
    return rows


def order_by_key(key: str) -> dict | None:
    conn = connect()
    row = conn.execute("SELECT * FROM orders WHERE idempotency_key = ?", (key,)).fetchone()
    conn.close()
    return dict(row) if row else None


def apply_order(key: str, ticker: str, side: str, quantity: float, price: float, currency: str, fx: float, trade_date: str) -> dict:
    """Executes an order in an atomic transaction. Idempotent by key."""
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM orders WHERE idempotency_key = ?", (key,)).fetchone()
        if existing:
            conn.execute("ROLLBACK")
            return dict(existing) | {"duplicate": True}
        cash = conn.execute("SELECT quantity FROM positions WHERE ticker='CASH_CHF'").fetchone()
        cash_qty = cash["quantity"] if cash else 0.0
        if side == "deposit":
            cash_delta = quantity
        else:
            gross = round(quantity * price * fx, 2)
            cash_delta = -gross if side == "buy" else gross
            pos = conn.execute("SELECT quantity FROM positions WHERE ticker=?", (ticker,)).fetchone()
            held = pos["quantity"] if pos else 0.0
            if side == "sell" and quantity > held + 1e-9:
                conn.execute("ROLLBACK")
                return {"error_code": "insufficient_position", "message": f"Sale of {quantity} {ticker} > position {held}", "retryable": False}
            if side == "buy" and cash_qty + cash_delta < -1e-6:
                conn.execute("ROLLBACK")
                return {"error_code": "insufficient_cash", "message": "Insufficient cash", "retryable": False}
            new_qty = held + quantity if side == "buy" else held - quantity
            if pos:
                conn.execute("UPDATE positions SET quantity=? WHERE ticker=?", (new_qty, ticker))
            else:
                conn.execute("INSERT INTO positions (ticker, quantity, currency, avg_cost) VALUES (?,?,?,?)", (ticker, new_qty, currency, price))
        if cash:
            conn.execute("UPDATE positions SET quantity=? WHERE ticker='CASH_CHF'", (round(cash_qty + cash_delta, 2),))
        else:
            conn.execute("INSERT INTO positions (ticker, quantity, currency) VALUES ('CASH_CHF', ?, 'CHF')", (round(cash_delta, 2),))
        conn.execute(
            "INSERT INTO orders (idempotency_key, ticker, side, quantity, price, currency, fx, cash_delta_chf, status, trade_date) "
            "VALUES (?,?,?,?,?,?,?,?, 'filled', ?)",
            (key, ticker, side, quantity, price, currency, fx, round(cash_delta, 2), trade_date),
        )
        conn.execute("COMMIT")
        return dict(conn.execute("SELECT * FROM orders WHERE idempotency_key = ?", (key,)).fetchone())
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
