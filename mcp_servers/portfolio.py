"""Servidor MCP `portfolio`: carteira, política, objetivos e cálculos determinísticos (sentinel/calc)."""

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

mcp = FastMCP("portfolio", instructions="Carteira do utilizador e cálculos em código. Os números vêm daqui, não do LLM.")


class LegIn(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0)


def _snap():
    return build_snapshot(scenario(), today())


@mcp.tool(description="Posições da carteira valorizadas em CHF (preço, câmbio, peso, classe) e posições unsupported.")
@guarded
def get_portfolio() -> dict:
    s = _snap()
    v = value_positions(s)
    return {"as_of": s.today.isoformat(), "base_currency": "CHF", **v}


@mcp.tool(description="Composição de um ETF (top 10 + outros), com emitente, peso e setor.")
@guarded
def get_etf_holdings(etf: str) -> dict:
    h = data.load_holdings().get(etf.upper())
    if not h:
        return error("not_found", f"{etf} não é um ETF com composição conhecida")
    return {"etf": etf.upper(), **h}


@mcp.tool(description="Exposição completa: classes vs perfil (drift), emitentes e setores com look-through dos ETFs, "
                      "moedas e violações da IPS (limite por emitente e setor).")
@guarded
def compute_exposure() -> dict:
    return calc_exposure(_snap())


@mcp.tool(description="Política de investimento (IPS): perfil ativo e pesos-alvo, limites, reserva, glide path, whitelist.")
@guarded
def get_policy() -> dict:
    p = data.load_policy()
    return {"active_profile": p.active_profile, "targets": p.targets, "class_instruments": p.class_instruments,
            "limits": p.limits.model_dump(), "reserve_months": p.reserve["months"], "glide_path": p.glide_path,
            "safe_assets": p.safe_assets, "whitelist": p.whitelist}


@mcp.tool(description="Objetivos com data do utilizador (id, nome, montante, data, prioridade).")
@guarded
def get_goals() -> dict:
    return {"goals": [g.model_dump(mode="json") for g in data.load_goals()]}


@mcp.tool(description="Risco dos objetivos face ao glide path: required_safe_chf, allocated_safe_chf, shortfall_chf e status "
                      "(on_track/at_risk/off_track), mais a reserva mínima em cash calculada a partir dos custos fixos.")
@guarded
def compute_goal_risk() -> dict:
    s = _snap()
    reserve = reserve_of(s)
    return {"reserve": reserve, **goals_of(s, reserve)}


@mcp.tool(description="Simula ordens (vendas antes de compras) sobre a carteira atual e devolve antes/depois: drift, "
                      "violações da IPS, reserva e défice dos objetivos. Não executa nada.")
@guarded
def simulate_rebalance(legs: list[LegIn]) -> dict:
    return calc_simulate(_snap(), [l.model_dump() for l in legs])


@mcp.tool(description="Reparte dinheiro novo (CHF) pelas regras do utilizador: 1) reserva em falta, 2) défice dos objetivos "
                      "em ativos seguros, 3) classes abaixo do peso-alvo do perfil. Devolve as pernas de compra e o troco.")
@guarded
def plan_contribution(amount_chf: float) -> dict:
    return calc_plan_contribution(_snap(), amount_chf)


if __name__ == "__main__":
    mcp.run(show_banner=False)
