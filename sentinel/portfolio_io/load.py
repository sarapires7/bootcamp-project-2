"""Constrói a fotografia (Snapshot) do dia a partir do ledger do broker e dos dados do cenário."""

from __future__ import annotations

from datetime import date

from sentinel import data
from sentinel.calc.snapshot import Snapshot
from sentinel.execution import ledger
from sentinel.schemas.domain import Position


def current_positions() -> list[Position]:
    return [Position(ticker=r["ticker"], quantity=r["quantity"], currency=r["currency"], avg_cost=r["avg_cost"],
                     status=r["status"], unsupported_reason=r["unsupported_reason"]) for r in ledger.positions()]


def build_snapshot(sid: str, d: date, positions: list[Position] | None = None, with_costs: bool = True) -> Snapshot:
    """Pode levantar data.DataError (ex.: feed de preços indisponível)."""
    positions = positions if positions is not None else current_positions()
    policy = data.load_policy()
    tickers = sorted({p.ticker for p in positions} | set(policy.whitelist))
    prices = data.get_prices(sid, d, tickers)
    costs = data.get_fixed_costs(sid, d) if with_costs else []
    return Snapshot(today=d, positions=positions, prices=prices, fx=data.fx_rates(d), instruments=data.load_instruments(),
                    holdings=data.load_holdings(), policy=policy, goals=data.load_goals(), fixed_costs=costs)
