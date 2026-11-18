"""Métricas agregadas de uma fotografia: exposição, reserva e objetivos."""

from __future__ import annotations

from sentinel.calc.exposure import compute_exposure
from sentinel.calc.goals import compute_goal_risk
from sentinel.calc.reserve import compute_reserve
from sentinel.calc.snapshot import Snapshot


def safe_holdings(s: Snapshot) -> tuple[float, float]:
    cash = sum(p.quantity for p in s.positions if p.ticker == "CASH_CHF")
    mm = 0.0
    for p in s.positions:
        if p.ticker in s.policy.safe_assets and p.ticker != "CASH_CHF" and p.status == "supported":
            px = s.price_chf(p.ticker)
            if px is not None:
                mm += p.quantity * px
    return cash, mm


def reserve_of(s: Snapshot) -> dict:
    cash, _ = safe_holdings(s)
    return compute_reserve(s.fixed_costs, s.policy.reserve["months"], cash, s.fx)


def goals_of(s: Snapshot, reserve: dict | None = None) -> dict:
    reserve = reserve or reserve_of(s)
    cash, mm = safe_holdings(s)
    return compute_goal_risk(s.goals, s.today, cash, mm, reserve["required_chf"], s.policy.glide_path["months_before_due"])


def portfolio_metrics(s: Snapshot) -> dict:
    exp = compute_exposure(s)
    reserve = reserve_of(s)
    goals = goals_of(s, reserve)
    return {
        "total_value_chf": exp["total_value_chf"],
        "class_weights": {c: r["weight"] for c, r in exp["by_class"]["classes"].items()},
        "total_abs_drift_pp": exp["by_class"]["total_abs_drift_pp"],
        "max_drift_pp": exp["by_class"]["max_drift_pp"],
        "violations": exp["violations"],
        "reserve": {k: reserve[k] for k in ("required_chf", "cash_chf", "shortfall_chf", "status")},
        "goals": [{k: g[k] for k in ("goal_id", "status", "required_safe_chf", "allocated_safe_chf", "shortfall_chf")} for g in goals["goals"]],
    }


def ips_violation_map(m: dict) -> dict[str, float]:
    """Mapa {chave: severidade} das violações da IPS (emitente, setor, reserva, objetivos)."""
    out = {f"{v['type']}:{v['ref']}": v["value"] - v["limit"] for v in m["violations"]}
    if m["reserve"]["shortfall_chf"] > 0:
        out["reserve_below"] = m["reserve"]["shortfall_chf"]
    for g in m["goals"]:
        if g["shortfall_chf"] > 0:
            out[f"goal:{g['goal_id']}"] = g["shortfall_chf"]
    return out
