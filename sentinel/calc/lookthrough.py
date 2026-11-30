"""Valuation and ETF look-through (issuer and sector)."""

from __future__ import annotations

from sentinel.calc.snapshot import Snapshot

OTHERS = "Other"


def value_positions(s: Snapshot) -> dict:
    """Values the supported positions in CHF. Unsupported and unpriced positions are left out of the total."""
    rows, unsupported, missing, stale = [], [], [], []
    for p in s.positions:
        if p.status == "unsupported" or p.ticker not in s.instruments:
            unsupported.append({"ticker": p.ticker, "quantity": p.quantity, "reason": p.unsupported_reason or "outside the whitelist"})
            continue
        px = s.price_chf(p.ticker)
        if px is None:
            missing.append(p.ticker)
            continue
        q = s.prices[p.ticker]
        if q.stale:
            stale.append(p.ticker)
        inst = s.instruments[p.ticker]
        rows.append({"ticker": p.ticker, "quantity": p.quantity, "price": q.close, "currency": q.currency,
                     "price_date": q.date, "stale": q.stale, "value_chf": round(p.quantity * px, 2),
                     "asset_class": inst.asset_class, "type": inst.type})
    total = round(sum(r["value_chf"] for r in rows), 2)
    for r in rows:
        r["weight"] = round(r["value_chf"] / total, 6) if total else 0.0
    return {"total_value_chf": total, "positions": rows, "unsupported": unsupported,
            "missing_prices": missing, "stale_tickers": stale}


def lookthrough(s: Snapshot, valued: dict) -> tuple[dict, dict]:
    """Returns (issuers, sectors) with values in CHF; the ETFs are opened through their holdings."""
    issuers: dict[str, dict] = {}
    sectors: dict[str, float] = {}

    def add_issuer(name: str, chf: float, via: str | None) -> None:
        row = issuers.setdefault(name, {"issuer": name, "direct_chf": 0.0, "via_etfs": {}, "total_chf": 0.0})
        if via is None:
            row["direct_chf"] += chf
        else:
            row["via_etfs"][via] = row["via_etfs"].get(via, 0.0) + chf
        row["total_chf"] += chf

    for r in valued["positions"]:
        inst = s.instruments[r["ticker"]]
        if inst.type == "etf":
            for h in s.holdings.get(r["ticker"], {}).get("holdings", []):
                chf = r["value_chf"] * h["weight"]
                add_issuer(h["issuer"] if h["issuer"] != OTHERS else f"{OTHERS} ({r['ticker']})", chf, r["ticker"])
                sectors[h["sector"]] = sectors.get(h["sector"], 0.0) + chf
        else:
            if inst.issuer:
                add_issuer(inst.issuer, r["value_chf"], None)
            sector = inst.sector or "Other (unclassified)"
            sectors[sector] = sectors.get(sector, 0.0) + r["value_chf"]
    return issuers, sectors
