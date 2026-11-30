"""Snapshot of the portfolio on a given day: the common input of all computations."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sentinel.calc.fx import to_chf
from sentinel.schemas.domain import FixedCost, Goal, Instrument, Policy, Position, PriceQuote


@dataclass
class Snapshot:
    today: date
    positions: list[Position]
    prices: dict[str, PriceQuote]
    fx: dict[str, float]
    instruments: dict[str, Instrument]
    holdings: dict
    policy: Policy
    goals: list[Goal]
    fixed_costs: list[FixedCost] = field(default_factory=list)

    def price_chf(self, ticker: str) -> float | None:
        q = self.prices.get(ticker)
        if q is None:
            return None
        return to_chf(q.close, q.currency, self.fx)

    def with_positions(self, positions: list[Position]) -> "Snapshot":
        return Snapshot(self.today, positions, self.prices, self.fx, self.instruments, self.holdings,
                        self.policy, self.goals, self.fixed_costs)
