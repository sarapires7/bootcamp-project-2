"""Minimum cash reserve from the fixed costs of the active contracts (SwissLife v1)."""

from __future__ import annotations

from sentinel.calc.fx import to_chf
from sentinel.schemas.domain import FixedCost


def compute_reserve(fixed_costs: list[FixedCost], months: float, cash_chf: float, fx: dict[str, float]) -> dict:
    known, missing, contracts = 0.0, [], []
    for c in fixed_costs:
        if c.missing or c.monthly_cost_amount is None:
            missing.append({"doc_id": c.doc_id, "provider": c.provider, "contract_type": c.contract_type,
                            "reason": "monthly_cost_amount is NULL in v1; it is not estimated"})
            continue
        chf = to_chf(c.monthly_cost_amount, c.currency or "CHF", fx)
        known += chf
        contracts.append({"doc_id": c.doc_id, "provider": c.provider, "contract_type": c.contract_type,
                          "monthly_chf": round(chf, 2), "excerpt": c.excerpt, "page": c.page, "start_date": c.start_date})
    required = round(months * known, 2)
    shortfall = round(max(required - cash_chf, 0.0), 2)
    status = "incomplete" if missing else ("below" if shortfall > 0 else "ok")
    return {"months": months, "known_monthly_chf": round(known, 2), "required_chf": required, "cash_chf": round(cash_chf, 2),
            "shortfall_chf": shortfall, "below_minimum": shortfall > 0, "complete": not missing, "status": status,
            "contracts": contracts, "missing": missing}
