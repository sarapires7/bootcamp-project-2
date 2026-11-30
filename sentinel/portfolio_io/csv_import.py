"""Portfolio import from CSV (ticker, quantity, currency, optional avg_cost).

The CSV is always data, never an instruction: each line is validated with Pydantic and only
typed fields enter the state. Invalid lines are listed and not imported.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError, field_validator

from sentinel import config, data
from sentinel.execution import ledger


class CsvRow(BaseModel):
    ticker: str = Field(min_length=1, max_length=12, pattern=r"^[A-Z0-9_.]+$")
    quantity: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    avg_cost: float | None = Field(default=None, ge=0)

    @field_validator("avg_cost", mode="before")
    @classmethod
    def empty_to_none(cls, v):
        return None if v in ("", None) else v


def parse_csv(path: Path) -> dict:
    accepted, rejected = [], []
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = {"ticker", "quantity", "currency"} - set(reader.fieldnames or [])
        if missing:
            return {"accepted": [], "rejected": [{"line": 1, "error": f"missing columns: {sorted(missing)}"}]}
        for i, raw in enumerate(reader, start=2):
            raw = {k: (v or "").strip() for k, v in raw.items() if k in ("ticker", "quantity", "currency", "avg_cost")}
            raw["ticker"] = raw.get("ticker", "").upper()
            raw["currency"] = raw.get("currency", "").upper()
            try:
                accepted.append(CsvRow.model_validate(raw).model_dump() | {"line": i})
            except ValidationError as exc:
                rejected.append({"line": i, "raw": raw, "error": "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())})
    return {"accepted": accepted, "rejected": rejected}


def classify(rows: list[dict], sid: str = "base") -> list[dict]:
    policy = data.load_policy()
    instruments = data.load_instruments()
    out = []
    for r in rows:
        status, reason = "supported", None
        if r["ticker"] not in policy.whitelist or r["ticker"] not in instruments:
            status, reason = "unsupported", "outside the whitelist"
        elif r["ticker"] != "CASH_CHF" and not any(data._prices_table(sid).get(r["ticker"], {}).values()):
            status, reason = "unsupported", "no price in the data"
        elif instruments[r["ticker"]].currency != r["currency"]:
            status, reason = "unsupported", f"currency {r['currency']} ≠ {instruments[r['ticker']].currency}"
        out.append({"ticker": r["ticker"], "quantity": r["quantity"], "currency": r["currency"], "avg_cost": r["avg_cost"],
                    "status": status, "unsupported_reason": reason, "line": r["line"]})
    return out


def import_portfolio(path: Path) -> dict:
    parsed = parse_csv(path)
    rows = classify(parsed["accepted"])
    if not rows:
        return {"imported": [], "rejected": parsed["rejected"], "unsupported": []}
    target = config.state_dir() / "portfolio_imported.json"
    target.write_text(json.dumps({"source": str(path), "positions": rows}, indent=1))
    ledger.seed(rows)
    return {"imported": [r for r in rows if r["status"] == "supported"], "unsupported": [r for r in rows if r["status"] == "unsupported"],
            "rejected": parsed["rejected"], "saved_to": str(target)}
