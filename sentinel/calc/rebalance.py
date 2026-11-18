"""Simulação de ordens (rebalance): aplica pernas a uma cópia da carteira e compara antes/depois."""

from __future__ import annotations

from sentinel.calc.metrics import ips_violation_map, portfolio_metrics
from sentinel.calc.snapshot import Snapshot
from sentinel.schemas.domain import Position


def apply_legs(s: Snapshot, legs: list[dict], contribution_chf: float = 0.0) -> tuple[list[Position], list[str], list[dict]]:
    """Vendas antes das compras. Devolve (novas posições, erros, pernas valorizadas)."""
    pos = {p.ticker: p.model_copy() for p in s.positions}
    errors, valued = [], []
    cash = pos.get("CASH_CHF") or Position(ticker="CASH_CHF", quantity=0.0, currency="CHF")
    pos["CASH_CHF"] = cash
    cash.quantity += contribution_chf
    total = sum(r for r in (p.quantity * (s.price_chf(p.ticker) or 0.0) for p in s.positions if p.status == "supported"))
    ordered = sorted(enumerate(legs), key=lambda il: 0 if il[1]["side"] == "sell" else 1)
    for idx, leg in ordered:
        t, side, qty = leg["ticker"], leg["side"], float(leg["quantity"])
        if side == "deposit":
            continue
        if t not in s.instruments:
            errors.append(f"perna {idx}: {t} não existe nos dados")
            continue
        px = s.price_chf(t)
        if px is None:
            errors.append(f"perna {idx}: {t} sem preço")
            continue
        value = round(qty * px, 2)
        valued.append({"index": idx, "ticker": t, "side": side, "quantity": qty, "price_chf": round(px, 4),
                       "value_chf": value, "pct_of_portfolio": round(value / total, 4) if total else 0.0,
                       "stale": s.prices[t].stale if t in s.prices else True})
        held = pos.get(t)
        if side == "sell":
            if held is None or qty > held.quantity + 1e-9:
                errors.append(f"perna {idx}: venda de {qty:g} {t} maior do que a posição ({held.quantity if held else 0:g})")
                continue
            held.quantity -= qty
            cash.quantity += value
        else:
            if held is None:
                held = Position(ticker=t, quantity=0.0, currency=s.instruments[t].currency)
                pos[t] = held
            held.quantity += qty
            cash.quantity -= value
    if cash.quantity < -0.01:
        errors.append(f"cash ficaria negativo ({cash.quantity:.2f} CHF)")
    valued.sort(key=lambda v: v["index"])
    return [p for p in pos.values() if p.quantity > 1e-9 or p.ticker == "CASH_CHF"], errors, valued


def simulate_rebalance(s: Snapshot, legs: list[dict], contribution_chf: float = 0.0) -> dict:
    before = portfolio_metrics(s)
    new_positions, errors, valued = apply_legs(s, legs, contribution_chf)
    after = portfolio_metrics(s.with_positions(new_positions))
    vb, va = ips_violation_map(before), ips_violation_map(after)
    worsened = [k for k in va if k in vb and va[k] > vb[k] + 1e-6]
    new = [k for k in va if k not in vb]
    return {
        "valid": not errors,
        "errors": errors,
        "legs": valued,
        "contribution_chf": contribution_chf,
        "before": before,
        "after": after,
        "ips": {"violations_before": vb, "violations_after": va, "worsened": worsened, "new": new},
        "goal_shortfall_delta": {g["goal_id"]: round(ga["shortfall_chf"] - g["shortfall_chf"], 2)
                                 for g, ga in zip(before["goals"], after["goals"])},
        "drift_delta_pp": round(after["total_abs_drift_pp"] - before["total_abs_drift_pp"], 2),
    }
