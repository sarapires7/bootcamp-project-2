"""MCP server `portfolio`: portfolio, policy, goals and deterministic computations (sentinel/calc)."""

from __future__ import annotations

from typing import Literal

from fastmcp import FastMCP
from pydantic import BaseModel, Field

from mcp_servers._common import error, guarded, scenario, today
from sentinel import data
from sentinel.calc.contribution import plan_contribution as calc_plan_contribution
from sentinel.calc.exposure import compute_exposure as calc_exposure
from sentinel.calc.lookthrough import value_positions
from sentinel.calc.metrics import goals_of, reserve_of
from sentinel.calc.rebalance import simulate_rebalance as calc_simulate
from sentinel.portfolio_io.load import build_snapshot

mcp = FastMCP("portfolio", instructions="The user's portfolio and computations in code. The numbers come from here, not from the LLM.")


class LegIn(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0)


def _snap():
    return build_snapshot(scenario(), today())


@mcp.tool(description="Portfolio positions valued in CHF (price, FX, weight, class) and unsupported positions.")
@guarded
def get_portfolio() -> dict:
    s = _snap()
    v = value_positions(s)
    return {"as_of": s.today.isoformat(), "base_currency": "CHF", **v}


@mcp.tool(description="Composition of an ETF (top 10 + other), with issuer, weight and sector.")
@guarded
def get_etf_holdings(etf: str) -> dict:
    h = data.load_holdings().get(etf.upper())
    if not h:
        return error("not_found", f"{etf} is not an ETF with known holdings")
    return {"etf": etf.upper(), **h}


@mcp.tool(description="Full exposure: classes vs profile (drift), issuers and sectors with ETF look-through, "
                      "currencies and IPS violations (issuer and sector limits).")
@guarded
def compute_exposure() -> dict:
    return calc_exposure(_snap())


@mcp.tool(description="Investment policy (IPS): active profile and target weights, limits, reserve, glide path, whitelist.")
@guarded
def get_policy() -> dict:
    p = data.load_policy()
    return {"active_profile": p.active_profile, "targets": p.targets, "class_instruments": p.class_instruments,
            "limits": p.limits.model_dump(), "reserve_months": p.reserve["months"], "glide_path": p.glide_path,
            "safe_assets": p.safe_assets, "whitelist": p.whitelist}


@mcp.tool(description="The user's dated goals (id, name, amount, date, priority).")
@guarded
def get_goals() -> dict:
    return {"goals": [g.model_dump(mode="json") for g in data.load_goals()]}


@mcp.tool(description="Goal risk against the glide path: required_safe_chf, allocated_safe_chf, shortfall_chf and status "
                      "(on_track/at_risk/off_track), plus the minimum cash reserve computed from the fixed costs.")
@guarded
def compute_goal_risk() -> dict:
    s = _snap()
    reserve = reserve_of(s)
    return {"reserve": reserve, **goals_of(s, reserve)}


@mcp.tool(description="Simulates orders (sells before buys) on the current portfolio and returns before/after: drift, "
                      "IPS violations, reserve and goal shortfall. Executes nothing.")
@guarded
def simulate_rebalance(legs: list[LegIn]) -> dict:
    return calc_simulate(_snap(), [l.model_dump() for l in legs])


@mcp.tool(description="Splits new money (CHF) by the user's rules: 1) missing reserve, 2) goal shortfall "
                      "in safe assets, 3) classes below the profile's target weight. Returns the buy legs and the change.")
@guarded
def plan_contribution(amount_chf: float) -> dict:
    return calc_plan_contribution(_snap(), amount_chf)


if __name__ == "__main__":
    mcp.run(show_banner=False)
