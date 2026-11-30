"""MCP server `broker` (simulated): SQLite ledger. Only the Executor uses it; no agent sees it.

Fault `crash_after_leg: N`: the process dies AFTER recording leg N and BEFORE answering.
"""

from __future__ import annotations

import os
from typing import Literal

from fastmcp import FastMCP

from mcp_servers._common import error, guarded, scenario, today
from sentinel import data, faults
from sentinel.execution import ledger

mcp = FastMCP("broker", instructions="Simulated broker. Orders are idempotent by idempotency_key.")


@mcp.tool(description="Executes an order at today's closing price. Idempotent: the same key never executes twice.")
@guarded
def place_order(idempotency_key: str, ticker: str, side: Literal["buy", "sell", "deposit"], quantity: float, leg_index: int = 0) -> dict:
    d = today()
    if side == "deposit":
        price, currency, fx = 1.0, "CHF", 1.0
    else:
        q = data.price_on(scenario(), ticker, d)
        if q is None:
            return error("no_price", f"No price for {ticker}")
        if q.stale:
            return error("stale_price", f"Price of {ticker} is stale; order refused", False)
        price, currency, fx = q.close, q.currency, data.fx_rates(d)[q.currency]
    result = ledger.apply_order(idempotency_key, ticker, side, quantity, price, currency, fx, d.isoformat())
    crash_at = faults.get(scenario()).get("crash_after_leg")
    if crash_at is not None and leg_index + 1 == int(crash_at) and "error_code" not in result and not result.get("duplicate"):
        if faults.fire_once("crash_after_leg"):
            os._exit(17)
    return result


@mcp.tool(description="Status of an order by idempotency_key.")
@guarded
def get_order(idempotency_key: str) -> dict:
    o = ledger.order_by_key(idempotency_key)
    return o if o else error("not_found", "Order does not exist")


@mcp.tool(description="Current positions in the broker ledger.")
@guarded
def get_positions() -> dict:
    return {"positions": ledger.positions()}


if __name__ == "__main__":
    mcp.run(show_banner=False)
