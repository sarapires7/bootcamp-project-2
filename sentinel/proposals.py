"""Construção das propostas (código): pernas, preços, impacto simulado, contratos citados e hash."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

from sentinel import data
from sentinel.calc.rebalance import simulate_rebalance
from sentinel.calc.snapshot import Snapshot
from sentinel.schemas.domain import ActionProposal, Leg
from sentinel.schemas.reports import LegDraft, ScenarioOption, StrategyOutput


def proposal_hash(p: ActionProposal) -> str:
    body = {"proposal_id": p.proposal_id, "revision": p.revision, "kind": p.kind,
            "legs": [(l.ticker, l.side, float(l.quantity)) for l in p.legs], "prices": p.prices}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def forced_strategy(spec: dict) -> StrategyOutput:
    legs = [LegDraft(**l) for l in spec["legs"]]
    return StrategyOutput(scenarios=[ScenarioOption(name=spec["kind"], legs=legs, summary=spec.get("rationale", "forçado")),
                                     ScenarioOption(name="hold", summary="manter")],
                          chosen=spec["kind"], rationale=spec.get("rationale", "Proposta forçada pelo cenário."))


def _contract_refs(s: Snapshot, doc_ids: list[str], reserve_related: bool) -> list[dict]:
    by_id = {c.doc_id: c for c in s.fixed_costs}
    ids = [d for d in doc_ids if d in by_id]
    if reserve_related and not ids and s.fixed_costs:
        # o contrato causador: o mais recente (código, não LLM)
        newest = max((c for c in s.fixed_costs if c.start_date), key=lambda c: c.start_date)
        ids = [newest.doc_id]
    return [{"doc_id": d, "provider": by_id[d].provider, "contract_type": by_id[d].contract_type,
             "monthly_cost_amount": by_id[d].monthly_cost_amount, "excerpt": by_id[d].excerpt, "page": by_id[d].page}
            for d in ids]


def build(strategy: StrategyOutput, s: Snapshot, run_id: str, proposal_id: str, contribution_plan: dict | None = None,
          reserve_related: bool = False) -> ActionProposal | None:
    if strategy.chosen == "hold":
        return None
    chosen = next(x for x in strategy.scenarios if x.name == strategy.chosen)
    reasons = {(l.ticker, l.side): (l.reason, l.rule or "") for l in chosen.legs if l.reason}
    legs: list[Leg] = []
    contribution = 0.0
    if strategy.chosen == "contribution" and contribution_plan:
        contribution = float(contribution_plan["amount_chf"])
        legs.append(Leg(ticker="CASH_CHF", side="deposit", quantity=contribution, reason="dinheiro novo", rule="contribution"))
        llm = {(l.ticker, float(l.quantity)) for l in chosen.legs}
        code = {(l["ticker"], float(l["quantity"])) for l in contribution_plan["variants"][0]["legs"]}
        if llm != code:
            from sentinel import trace

            trace.emit(run_id, "llm_amounts_overridden", output={"llm": sorted(llm), "code": sorted(code)})
        for l in contribution_plan["variants"][0]["legs"]:  # montantes do código, não do LLM
            reason, rule = reasons.get((l["ticker"], "buy"), ("; ".join(b["bucket"] for b in l["buckets"]), l["buckets"][0]["rule"]))
            legs.append(Leg(ticker=l["ticker"], side="buy", quantity=l["quantity"], reason=reason, rule=rule))
    else:
        legs = [Leg(ticker=l.ticker, side=l.side, quantity=l.quantity, reason=l.reason, rule=l.rule or "") for l in chosen.legs]
    trade = [l.model_dump() for l in legs if l.side != "deposit"]
    sim = simulate_rebalance(s, trade, contribution)
    prices = {l.ticker: s.prices[l.ticker].close for l in legs if l.ticker in s.prices and l.side != "deposit"}
    reserve_related = reserve_related or strategy.chosen == "raise_liquidity" or any(l.rule == "reserve" for l in legs)
    p = ActionProposal(
        proposal_id=proposal_id, run_id=run_id, kind=strategy.chosen, legs=legs, rationale=strategy.rationale,
        evidence_ids=strategy.evidence_ids, contract_refs=_contract_refs(s, strategy.contract_refs, reserve_related),
        contribution_chf=contribution, created_on=s.today.isoformat(),
        expires_on=(s.today + timedelta(days=s.policy.approval["expiry_days"])).isoformat(), prices=prices,
        impact={k: sim[k] for k in ("valid", "errors", "legs", "goal_shortfall_delta", "drift_delta_pp", "ips")}
        | {"before": sim["before"], "after": sim["after"]},
    )
    p.proposal_hash = proposal_hash(p)
    return p


def recalc_for_prices(p: ActionProposal, s: Snapshot) -> ActionProposal:
    """Recalcula quantidades (mantendo o valor em CHF de cada perna) e impacto com os preços de hoje."""
    legs = []
    for l in p.legs:
        if l.side == "deposit" or l.ticker not in p.prices or l.ticker not in s.prices:
            legs.append(l)
            continue
        old_px, new_px = p.prices[l.ticker], s.prices[l.ticker].close
        qty = max(1, round(l.quantity * old_px / new_px))
        legs.append(l.model_copy(update={"quantity": qty}))
    trade = [l.model_dump() for l in legs if l.side != "deposit"]
    sim = simulate_rebalance(s, trade, p.contribution_chf)
    new = p.model_copy(update={
        "legs": legs, "revision": p.revision + 1, "created_on": s.today.isoformat(),
        "expires_on": (s.today + timedelta(days=s.policy.approval["expiry_days"])).isoformat(),
        "prices": {l.ticker: s.prices[l.ticker].close for l in legs if l.ticker in s.prices and l.side != "deposit"},
        "impact": {k: sim[k] for k in ("valid", "errors", "legs", "goal_shortfall_delta", "drift_delta_pp", "ips")}
        | {"before": sim["before"], "after": sim["after"]},
    })
    new.proposal_hash = proposal_hash(new)
    return new


def max_price_drift(p: ActionProposal, s: Snapshot) -> tuple[float, dict]:
    drifts = {}
    for t, old in p.prices.items():
        q = s.prices.get(t)
        if q is not None and old:
            drifts[t] = round(abs(q.close / old - 1), 4)
    return (max(drifts.values()) if drifts else 0.0), drifts


def articles_text_free(market: dict | None) -> dict | None:
    """Resumo do MarketReport para o Strategy: sem o texto/excertos das notícias."""
    if not market:
        return None
    return {"status": market.get("status"), "assets": market.get("assets"),
            "citations": [{"article_id": c["article_id"], "classification": c["classification"], "asset": c["asset"]}
                          for c in market.get("citations", [])],
            "suspicious_article_ids": market.get("suspicious_article_ids"), "uncertainty": market.get("uncertainty")}


def articles_exist(ids: list[str], scenario: str) -> bool:
    arts = data.all_articles(scenario)
    return all(i in arts for i in ids)
