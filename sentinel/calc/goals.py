"""Risco dos objetivos com data (glide path da IPS). Determinístico, não é previsão.

Nos `months_before_due` meses antes da data, a fração máxima do objetivo em ativos de risco
desce linearmente de 100% (a 12 meses) até 0% (no último mês). Antes disso, não há limite.
"""

from __future__ import annotations

from datetime import date

DAYS_PER_MONTH = 30.4375


def months_left(today: date, due: date) -> float:
    return (due - today).days / DAYS_PER_MONTH


def max_risk_fraction(today: date, due: date, window_months: int = 12) -> float:
    m = months_left(today, due)
    if m >= window_months:
        return 1.0
    if m <= 1:
        return 0.0
    return (m - 1) / (window_months - 1)


def compute_goal_risk(goals, today: date, cash_chf: float, money_market_chf: float, reserve_required_chf: float,
                      window_months: int = 12) -> dict:
    """Afetação: 1) a reserva usa primeiro o cash; 2) o resto seguro vai aos objetivos por prioridade."""
    cash_for_goals = max(cash_chf - reserve_required_chf, 0.0)
    safe_available = cash_for_goals + money_market_chf
    remaining = safe_available
    rows = []
    for g in sorted(goals, key=lambda g: g.priority):
        f = max_risk_fraction(today, g.due_date, window_months)
        required = round(g.amount_chf * (1 - f), 2)
        allocated = round(min(remaining, required), 2)
        remaining -= allocated
        shortfall = round(max(required - allocated, 0.0), 2)
        if shortfall <= 0.005:
            status = "on_track"
        elif shortfall <= 0.10 * g.amount_chf:
            status = "at_risk"
        else:
            status = "off_track"
        rows.append({"goal_id": g.id, "name": g.name, "amount_chf": g.amount_chf, "due_date": g.due_date.isoformat(),
                     "priority": g.priority, "months_left": round(months_left(today, g.due_date), 2),
                     "max_risk_fraction": round(f, 4), "required_safe_chf": required, "allocated_safe_chf": allocated,
                     "shortfall_chf": shortfall, "at_risk_chf": round(g.amount_chf - allocated, 2), "status": status})
    return {"as_of": today.isoformat(), "safe_available_chf": round(safe_available, 2),
            "reserve_required_chf": round(reserve_required_chf, 2), "goals": rows}
