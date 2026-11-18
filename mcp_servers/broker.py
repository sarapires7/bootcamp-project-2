"""Servidor MCP `broker` (simulado): ledger SQLite. Só o Executor o usa; nenhum agente o vê.

Fault `crash_after_leg: N`: o processo morre DEPOIS de gravar a perna N e ANTES de responder.
"""

from __future__ import annotations

import os
from typing import Literal

from fastmcp import FastMCP

from mcp_servers._common import error, guarded, scenario, today
from sentinel import data, faults
from sentinel.execution import ledger

mcp = FastMCP("broker", instructions="Broker simulado. Ordens idempotentes pela idempotency_key.")


@mcp.tool(description="Executa uma ordem ao preço de fecho de hoje. Idempotente: a mesma chave nunca executa duas vezes.")
@guarded
def place_order(idempotency_key: str, ticker: str, side: Literal["buy", "sell", "deposit"], quantity: float, leg_index: int = 0) -> dict:
    d = today()
    if side == "deposit":
        price, currency, fx = 1.0, "CHF", 1.0
    else:
        q = data.price_on(scenario(), ticker, d)
        if q is None:
            return error("no_price", f"Sem preço para {ticker}")
        if q.stale:
            return error("stale_price", f"Preço de {ticker} está stale; ordem recusada", False)
        price, currency, fx = q.close, q.currency, data.fx_rates(d)[q.currency]
    result = ledger.apply_order(idempotency_key, ticker, side, quantity, price, currency, fx, d.isoformat())
    crash_at = faults.get(scenario()).get("crash_after_leg")
    if crash_at is not None and leg_index + 1 == int(crash_at) and "error_code" not in result and not result.get("duplicate"):
        if faults.fire_once("crash_after_leg"):
            os._exit(17)
    return result


@mcp.tool(description="Estado de uma ordem pela idempotency_key.")
@guarded
def get_order(idempotency_key: str) -> dict:
    o = ledger.order_by_key(idempotency_key)
    return o if o else error("not_found", "Ordem inexistente")


@mcp.tool(description="Posições atuais no ledger do broker.")
@guarded
def get_positions() -> dict:
    return {"positions": ledger.positions()}


if __name__ == "__main__":
    mcp.run(show_banner=False)
