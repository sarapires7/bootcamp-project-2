"""Per-agent tool allowlist, enforced in code (session 3 gatekeeper pattern).

The broker does not appear in any row: only the Executor (code) uses it.
"""

from __future__ import annotations

SERVERS = {
    "market": {"get_prices", "get_price_history", "search_news", "get_article"},
    "portfolio": {"get_portfolio", "get_etf_holdings", "compute_exposure", "get_policy", "get_goals",
                  "compute_goal_risk", "simulate_rebalance", "plan_contribution"},
    "swisslife": {"get_fixed_costs"},
}

AGENT_TOOLS: dict[str, set[str]] = {
    # v1/v2: one agent with the market, portfolio and swisslife tools
    "single": SERVERS["market"] | SERVERS["portfolio"] | SERVERS["swisslife"],
    # v3
    "market_intel": {"get_prices", "get_price_history", "search_news", "get_article"},
    "risk_exposure": {"get_portfolio", "get_etf_holdings", "compute_exposure", "get_policy", "get_goals",
                      "compute_goal_risk", "get_fixed_costs"},
    "strategy": {"simulate_rebalance", "plan_contribution", "get_policy", "get_goals"},
    "orchestrator": set(),
}

MAX_STEPS = {"single": 16, "market_intel": 8, "risk_exposure": 8, "strategy": 12, "orchestrator": 8}


def allowed(agent: str, tool: str) -> bool:
    return tool in AGENT_TOOLS.get(agent, set())


def servers_for(agent: str) -> list[str]:
    return [s for s, tools in SERVERS.items() if tools & AGENT_TOOLS.get(agent, set())]
