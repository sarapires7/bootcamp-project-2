"""Recomendação de dinheiro novo: regras do utilizador, nunca previsões.

Ordem: 1) reserva mínima em falta (fica em cash); 2) défice dos objetivos, por prioridade,
em ativos seguros (ETF monetário); 3) o resto pelas classes mais abaixo do peso-alvo,
proporcional ao défice, com o ETF da whitelist mapeado para cada classe.
"""

from __future__ import annotations

import math

from sentinel.calc.lookthrough import value_positions
from sentinel.calc.metrics import goals_of, reserve_of
from sentinel.calc.rebalance import simulate_rebalance
from sentinel.calc.snapshot import Snapshot
from sentinel.schemas.domain import ASSET_CLASSES


def _instrument_for(s: Snapshot, cls: str) -> tuple[str | None, float | None, str | None]:
    t = s.policy.class_instruments.get(cls)
    if not t or t not in s.policy.whitelist:
        return None, None, f"classe {cls} sem instrumento na whitelist"
    q = s.prices.get(t)
    if q is None or q.stale:
        return None, None, f"{t} sem preço válido (stale ou em falta)"
    return t, s.price_chf(t), None


def plan_contribution(s: Snapshot, amount_chf: float) -> dict:
    if amount_chf <= 0:
        return {"error_code": "invalid_amount", "message": "O montante tem de ser positivo", "retryable": False}
    remain = float(amount_chf)
    allocations, notes = [], []
    buys: dict[str, dict] = {}
    cash_kept = 0.0

    def buy(ticker: str, units: int, px: float, bucket: str, rule: str) -> float:
        if units <= 0:
            return 0.0
        b = buys.setdefault(ticker, {"ticker": ticker, "side": "buy", "quantity": 0, "price_chf": round(px, 4), "value_chf": 0.0, "buckets": []})
        b["quantity"] += units
        b["value_chf"] = round(b["quantity"] * px, 2)
        b["buckets"].append({"bucket": bucket, "rule": rule, "units": units})
        return units * px

    # 1) reserva
    reserve = reserve_of(s)
    if reserve["shortfall_chf"] > 0 and remain > 0:
        a = round(min(remain, reserve["shortfall_chf"]), 2)
        remain -= a
        cash_kept += a
        allocations.append({"bucket": "reserve", "rule": "reserve", "amount_chf": a,
                            "detail": f"reserva mínima em falta: {reserve['shortfall_chf']:.2f} CHF (fica em cash)",
                            "contracts": [c["doc_id"] for c in reserve["contracts"]]})
    # 2) objetivos
    goals = goals_of(s, reserve)
    mm_ticker, mm_px, mm_err = _instrument_for(s, "money_market_cash")
    for g in goals["goals"]:
        if remain <= 0 or g["shortfall_chf"] <= 0:
            continue
        a = min(remain, g["shortfall_chf"])
        spent = 0.0
        if mm_ticker:
            spent = buy(mm_ticker, math.floor(a / mm_px), mm_px, f"goal:{g['goal_id']}", "goal")
        else:
            notes.append(mm_err)
        kept = round(a - spent, 2)
        cash_kept += kept
        remain -= a
        allocations.append({"bucket": f"goal:{g['goal_id']}", "rule": "goal", "amount_chf": round(a, 2),
                            "detail": f"{g['name']}: défice de {g['shortfall_chf']:.2f} CHF face ao glide path",
                            "spent_chf": round(spent, 2), "kept_in_cash_chf": kept})
    # 3) classes abaixo do peso-alvo
    if remain > 0.01:
        valued = value_positions(s)
        total_after = valued["total_value_chf"] + amount_chf
        values = {c: 0.0 for c in ASSET_CLASSES}
        for r in valued["positions"]:
            values[r["asset_class"]] += r["value_chf"]
        values["money_market_cash"] += amount_chf - remain  # o que já foi para reserva/objetivos
        targets = s.policy.targets
        deficits = {c: max(targets[c] * total_after - values[c], 0.0) for c in ASSET_CLASSES}
        tot_def = sum(deficits.values())
        weights = {c: (d / tot_def) for c, d in deficits.items()} if tot_def > 0 else dict(targets)
        pool = remain
        for c in sorted(ASSET_CLASSES, key=lambda c: -weights[c]):
            share = pool * weights[c]
            if share <= 0:
                continue
            t, px, err = _instrument_for(s, c)
            spent = 0.0
            if t:
                spent = buy(t, math.floor(min(share, remain) / px), px, f"class:{c}", "profile")
            elif err:
                notes.append(err)
            remain -= spent
            allocations.append({"bucket": f"class:{c}", "rule": "profile", "amount_chf": round(share, 2),
                                "detail": f"{c} abaixo do alvo do perfil {s.policy.active_profile} em {deficits[c]:.2f} CHF",
                                "spent_chf": round(spent, 2)})
        cash_kept += remain
        remain = 0.0
    legs = list(buys.values())
    sim = simulate_rebalance(s, [{"ticker": l["ticker"], "side": "buy", "quantity": l["quantity"]} for l in legs], amount_chf)
    return {
        "amount_chf": amount_chf,
        "profile": s.policy.active_profile,
        "variants": [{"variant_id": "rules", "legs": legs, "allocations": allocations,
                      "cash_kept_chf": round(cash_kept, 2), "buys_total_chf": round(sum(l["value_chf"] for l in legs), 2)}],
        "notes": notes,
        "simulation": {k: sim[k] for k in ("valid", "errors", "before", "after", "goal_shortfall_delta", "drift_delta_pp", "ips")},
        "disclaimer": "Recomendação calculada só a partir das regras do utilizador (perfil, objetivos, reserva, whitelist). Não é uma previsão nem aconselhamento financeiro.",
    }
