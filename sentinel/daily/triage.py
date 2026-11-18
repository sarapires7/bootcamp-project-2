"""Triagem determinística do check diário (código, sem LLM)."""

from __future__ import annotations

from datetime import date, timedelta

from sentinel import data
from sentinel.calc.exposure import compute_exposure
from sentinel.calc.metrics import goals_of, reserve_of
from sentinel.portfolio_io.load import build_snapshot
from sentinel.schemas.domain import Signal
from sentinel.state import store


def triage(sid: str, today: date, prev: dict | None) -> tuple[list[Signal], dict]:
    """prev = estado guardado pelo último daily ({date, prices, goals}). Devolve (sinais, novo estado)."""
    policy = data.load_policy()
    thr = policy.triage["price_move_threshold"]
    signals: list[Signal] = []
    state = {"date": today.isoformat(), "prices": {}, "goals": {}}
    prev_date = date.fromisoformat(prev["date"]) if prev else today - timedelta(days=1)
    try:
        snap = build_snapshot(sid, today)
    except data.DataError as exc:
        signals.append(Signal(type="feed_unavailable", asset="market", value=1.0, detail=exc.error["message"]))
        snap = None
    held: list[str] = []
    if snap:
        held = [p.ticker for p in snap.positions if p.status == "supported" and p.ticker != "CASH_CHF" and p.quantity > 0]
        stale = [t for t in held if t in snap.prices and snap.prices[t].stale]
        if stale:
            signals.append(Signal(type="stale_prices", asset=",".join(stale), value=float(len(stale)), detail="preços stale não usados como facto"))
        for t in held:
            q = snap.prices.get(t)
            if q is None or q.stale:
                continue
            state["prices"][t] = q.close
            ref = (prev or {}).get("prices", {}).get(t)
            if ref is None:
                rq = data.price_on(sid, t, prev_date, apply_faults=False)
                ref = rq.close if rq else None
            if ref:
                chg = q.close / ref - 1
                if abs(chg) >= thr:
                    signals.append(Signal(type="price_move", asset=t, value=round(chg, 4), threshold=thr,
                                          detail=f"desde {prev_date.isoformat()}"))
        if not stale:
            exp = compute_exposure(snap)
            for v in exp["violations"]:
                signals.append(Signal(type=v["type"], asset=v["ref"], value=v["value"], threshold=v["limit"],
                                      detail=f"look-through (direta {v.get('direct_pct', 0):.2%})" if v["type"] == "issuer_limit" else "look-through"))
            for d in exp["drift_alerts"]:
                signals.append(Signal(type="drift", asset=d["ref"], value=round(d["value"] / 100, 4), threshold=d["limit"] / 100))
            reserve = reserve_of(snap)
            if reserve["below_minimum"]:
                signals.append(Signal(type="reserve_below", asset="reserve", value=round(reserve["shortfall_chf"] / reserve["required_chf"], 4),
                                      threshold=0.0, detail=f"falta {reserve['shortfall_chf']:.2f} CHF"))
            if not reserve["complete"]:
                signals.append(Signal(type="reserve_incomplete", asset="reserve", value=float(len(reserve["missing"])),
                                      detail="custo em falta: " + ", ".join(m["doc_id"] for m in reserve["missing"])))
            for g in goals_of(snap, reserve)["goals"]:
                state["goals"][g["goal_id"]] = g["status"]
                if g["status"] in ("at_risk", "off_track") and (prev or {}).get("goals", {}).get(g["goal_id"]) != g["status"]:
                    signals.append(Signal(type="goal_status", asset=g["goal_id"], value=round(g["shortfall_chf"] / g["amount_chf"], 4),
                                          threshold=0.0, detail=f"{g['status']}: défice {g['shortfall_chf']:.2f} CHF"))
    for t in held:
        try:
            arts = data.search_news(sid, today, t, since=prev_date + timedelta(days=1))
        except data.DataError:
            continue
        for a in arts:
            signals.append(Signal(type="news", asset=f"{t}:{a['id']}", value=1.0, detail=a["title"][:80]))
    for item in store.list_inbox(kind="proposal", status="pending"):
        if item["expires_at"] and item["expires_at"] < today.isoformat():
            store.update_inbox(item["item_id"], status="expired")
            signals.append(Signal(type="proposal_expired", asset=item["item_id"], value=1.0, detail=f"expirou a {item['expires_at']}"))
    return signals, state
