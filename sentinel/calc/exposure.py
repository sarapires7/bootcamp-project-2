"""Exposição: classes vs perfil (drift), emitentes e setores com look-through, moedas, violações da IPS."""

from __future__ import annotations

from sentinel.calc.lookthrough import OTHERS, lookthrough, value_positions
from sentinel.calc.snapshot import Snapshot
from sentinel.schemas.domain import ASSET_CLASSES

UNCLASSIFIED = "Outros (não classificado)"
NON_LIMIT_SECTORS = {UNCLASSIFIED, "Money Market", "Cash"}


def class_weights(valued: dict) -> dict[str, float]:
    total = valued["total_value_chf"]
    out = {c: 0.0 for c in ASSET_CLASSES}
    for r in valued["positions"]:
        out[r["asset_class"]] += r["value_chf"]
    return {c: (v / total if total else 0.0) for c, v in out.items()}


def drift_table(s: Snapshot, valued: dict) -> dict:
    weights = class_weights(valued)
    targets = s.policy.targets
    rows = {}
    for c in ASSET_CLASSES:
        value = sum(r["value_chf"] for r in valued["positions"] if r["asset_class"] == c)
        rows[c] = {"value_chf": round(value, 2), "weight": round(weights[c], 4), "target": targets[c],
                   "drift_pp": round((weights[c] - targets[c]) * 100, 2)}
    total_abs = round(sum(abs(r["drift_pp"]) for r in rows.values()), 2)
    max_abs = max((abs(r["drift_pp"]) for r in rows.values()), default=0.0)
    return {"profile": s.policy.active_profile, "classes": rows, "total_abs_drift_pp": total_abs, "max_drift_pp": round(max_abs, 2)}


def compute_exposure(s: Snapshot) -> dict:
    valued = value_positions(s)
    total = valued["total_value_chf"]
    issuers, sectors = lookthrough(s, valued)
    limits = s.policy.limits
    issuer_rows = []
    for row in issuers.values():
        if row["issuer"].startswith(OTHERS):
            continue
        issuer_rows.append({
            "issuer": row["issuer"],
            "direct_chf": round(row["direct_chf"], 2),
            "via_etfs_chf": {k: round(v, 2) for k, v in row["via_etfs"].items()},
            "total_chf": round(row["total_chf"], 2),
            "direct_pct": round(row["direct_chf"] / total, 4) if total else 0.0,
            "lookthrough_pct": round(row["total_chf"] / total, 4) if total else 0.0,
        })
    issuer_rows.sort(key=lambda r: -r["lookthrough_pct"])
    sector_rows = sorted(({"sector": k, "value_chf": round(v, 2), "pct": round(v / total, 4) if total else 0.0}
                          for k, v in sectors.items()), key=lambda r: -r["pct"])
    currencies: dict[str, float] = {}
    for r in valued["positions"]:
        currencies[r["currency"]] = currencies.get(r["currency"], 0.0) + r["value_chf"]
    drift = drift_table(s, valued)
    violations = [{"type": "issuer_limit", "ref": r["issuer"], "value": r["lookthrough_pct"], "limit": limits.max_issuer_pct,
                   "direct_pct": r["direct_pct"]}
                  for r in issuer_rows if r["lookthrough_pct"] > limits.max_issuer_pct]
    violations += [{"type": "sector_limit", "ref": r["sector"], "value": r["pct"], "limit": limits.max_sector_pct}
                   for r in sector_rows if r["sector"] not in NON_LIMIT_SECTORS and r["pct"] > limits.max_sector_pct]
    drift_alerts = [{"type": "drift", "ref": c, "value": row["drift_pp"], "limit": limits.max_drift_pp}
                    for c, row in drift["classes"].items() if abs(row["drift_pp"]) > limits.max_drift_pp]
    return {
        "as_of": s.today.isoformat(),
        "total_value_chf": total,
        "positions": valued["positions"],
        "unsupported": valued["unsupported"],
        "missing_prices": valued["missing_prices"],
        "stale_tickers": valued["stale_tickers"],
        "by_class": drift,
        "by_issuer": issuer_rows,
        "by_sector": sector_rows,
        "by_currency": {k: round(v / total, 4) if total else 0.0 for k, v in currencies.items()},
        "violations": violations,
        "drift_alerts": drift_alerts,
    }


def issuer_exposure(s: Snapshot, issuer: str) -> dict | None:
    exp = compute_exposure(s)
    for r in exp["by_issuer"]:
        if r["issuer"].lower() == issuer.lower():
            return r
    return None
