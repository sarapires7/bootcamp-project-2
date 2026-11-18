"""Modelos de domínio: instrumentos, carteira, política, objetivos, contratos, sinais e propostas."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

AssetClass = Literal["world_equity", "us_tech_equity", "swiss_equity", "money_market_cash"]
ASSET_CLASSES: tuple[str, ...] = ("world_equity", "us_tech_equity", "swiss_equity", "money_market_cash")


class Instrument(BaseModel):
    ticker: str
    name: str
    type: Literal["stock", "etf", "money_market", "cash"]
    asset_class: AssetClass
    currency: str
    issuer: str | None = None
    sector: str | None = None


class Position(BaseModel):
    ticker: str
    quantity: float
    currency: str
    avg_cost: float | None = None
    status: Literal["supported", "unsupported"] = "supported"
    unsupported_reason: str | None = None


class Limits(BaseModel):
    max_issuer_pct: float
    max_sector_pct: float
    max_drift_pp: float
    max_order_pct: float
    max_price_drift: float


class Policy(BaseModel):
    version: int = 1
    base_currency: str = "CHF"
    active_profile: str
    profiles: dict[str, dict[str, float]]
    class_instruments: dict[str, str]
    limits: Limits
    reserve: dict[str, float]
    glide_path: dict[str, int]
    triage: dict[str, float]
    approval: dict[str, int]
    memory: dict[str, int]
    safe_assets: list[str]
    whitelist: list[str]

    @property
    def targets(self) -> dict[str, float]:
        return self.profiles[self.active_profile]


class Goal(BaseModel):
    id: str
    name: str
    amount_chf: float = Field(gt=0)
    due_date: date
    priority: int = 1


class FixedCost(BaseModel):
    doc_id: str
    provider: str | None
    contract_type: str | None
    monthly_cost_amount: float | None
    currency: str | None
    excerpt: str | None
    page: int | None
    start_date: str | None
    missing: bool = False


class PriceQuote(BaseModel):
    ticker: str
    date: str
    close: float
    currency: str
    stale: bool = False


class Signal(BaseModel):
    type: Literal["price_move", "issuer_limit", "sector_limit", "drift", "reserve_below", "reserve_incomplete",
                  "goal_status", "stale_prices", "feed_unavailable", "news", "proposal_expired"]
    asset: str
    value: float
    threshold: float | None = None
    detail: str = ""
    suppressed: bool = False

    @property
    def key(self) -> str:
        return f"{self.type}:{self.asset}"


class Leg(BaseModel):
    ticker: str
    side: Literal["buy", "sell", "deposit"]
    quantity: float = Field(gt=0)
    reason: str = ""
    rule: str = ""


class ActionProposal(BaseModel):
    proposal_id: str
    run_id: str
    kind: Literal["rebalance", "reduce", "raise_liquidity", "contribution", "hold"]
    legs: list[Leg]
    rationale: str
    evidence_ids: list[str] = []
    contract_refs: list[dict] = []
    contribution_chf: float = 0.0
    created_on: str
    expires_on: str
    prices: dict[str, float]
    impact: dict = {}
    proposal_hash: str = ""
    revision: int = 1
