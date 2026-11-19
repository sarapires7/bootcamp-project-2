"""Allowlist de tools por agente, aplicada em código (padrão do gatekeeper da sessão 3).

O broker não aparece em nenhuma linha: só o Executor (código) o usa.
"""

from __future__ import annotations

SERVERS = {
    "market": {"get_prices", "get_price_history", "search_news", "get_article"},
    "portfolio": {"get_portfolio", "get_etf_holdings", "compute_exposure", "get_policy", "get_goals",
                  "compute_goal_risk", "simulate_rebalance", "plan_contribution"},
    "swisslife": {"get_fixed_costs"},
}

AGENT_TOOLS: dict[str, set[str]] = {
    # v1/v2: um agente com as tools de market, portfolio e swisslife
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
