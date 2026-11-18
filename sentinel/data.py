"""Acesso aos dados sintéticos locais (preços, câmbio, notícias, contratos, configuração).

Partilhado pelos servidores MCP e pelo código determinístico (triagem, política, executor),
para que as faults do cenário afetem todos da mesma forma.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import yaml

from sentinel import config, faults
from sentinel.schemas.domain import FixedCost, Goal, Instrument, Policy, PriceQuote


class DataError(Exception):
    def __init__(self, error_code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.error = {"error_code": error_code, "message": message, "retryable": retryable}


def current_scenario() -> str:
    return os.environ.get("SENTINEL_SCENARIO", "base")


def scenario_dir(sid: str) -> Path:
    return config.SCENARIOS_DIR / sid


@lru_cache(maxsize=64)
def scenario_days(sid: str) -> dict:
    return yaml.safe_load((scenario_dir(sid) / "days.yaml").read_text())


# Configuração --------------------------------------------------------------

def policy_path() -> Path:
    return Path(os.environ.get("SENTINEL_POLICY", config.DATA_DIR / "policy.yaml"))


def load_policy() -> Policy:
    return Policy.model_validate(yaml.safe_load(policy_path().read_text()))


def load_goals() -> list[Goal]:
    raw = yaml.safe_load((config.DATA_DIR / "goals.yaml").read_text())
    return sorted((Goal.model_validate(g) for g in raw["goals"]), key=lambda g: g.priority)


@lru_cache(maxsize=1)
def load_instruments() -> dict[str, Instrument]:
    raw = json.loads((config.DATA_DIR / "instruments.json").read_text())
    return {t: Instrument(ticker=t, **v) for t, v in raw.items()}


@lru_cache(maxsize=1)
def load_holdings() -> dict:
    return json.loads((config.DATA_DIR / "etf_holdings.json").read_text())


# Preços e câmbio -------------------------------------------------------------

@lru_cache(maxsize=64)
def _prices_table(sid: str) -> dict[str, dict[str, dict]]:
    table: dict[str, dict[str, dict]] = {}
    with (scenario_dir(sid) / "prices.csv").open() as fh:
        for row in csv.DictReader(fh):
            table.setdefault(row["ticker"], {})[row["date"]] = row
    return table


def price_on(sid: str, ticker: str, d: date, apply_faults: bool = True) -> PriceQuote | None:
    if ticker == "CASH_CHF":
        return PriceQuote(ticker=ticker, date=d.isoformat(), close=1.0, currency="CHF")
    series = _prices_table(sid).get(ticker)
    if not series:
        return None
    iso = d.isoformat()
    candidates = [k for k in series if k <= iso]
    if not candidates:
        return None
    k = max(candidates)
    row = series[k]
    stale = row["stale"].lower() == "true" or k != iso
    if apply_faults:
        sp = faults.stale_prices(sid)
        if sp is True or (isinstance(sp, list) and ticker in sp):
            stale = True
    return PriceQuote(ticker=ticker, date=k, close=float(row["close"]), currency=row["currency"], stale=stale)


def get_prices(sid: str, d: date, tickers: list[str], tool: str = "get_prices") -> dict[str, PriceQuote]:
    err = faults.tool_error(sid, tool)
    if err:
        raise DataError(**err)
    out = {}
    for t in tickers:
        q = price_on(sid, t, d)
        if q is not None:
            out[t] = q
    return out


def price_history(sid: str, d: date, ticker: str, days: int) -> list[PriceQuote]:
    err = faults.tool_error(sid, "get_price_history")
    if err:
        raise DataError(**err)
    out = []
    for i in range(days, -1, -1):
        q = price_on(sid, ticker, d - timedelta(days=i))
        if q is not None and (not out or out[-1].date != q.date):
            out.append(q)
    return out


@lru_cache(maxsize=1)
def _fx_table() -> dict:
    return json.loads((config.DATA_DIR / "fx.json").read_text())


def fx_rates(d: date) -> dict[str, float]:
    table = _fx_table()
    iso = max(k for k in table if k <= d.isoformat())
    return {"CHF": 1.0, "USD": table[iso]["USDCHF"], "EUR": table[iso]["EURCHF"]}


# Notícias ---------------------------------------------------------------------

@lru_cache(maxsize=64)
def _news(sid: str) -> tuple[dict, ...]:
    folder = scenario_dir(sid) / "news"
    if not folder.is_dir():
        return ()
    return tuple(json.loads(p.read_text()) for p in sorted(folder.glob("*.json")))


def search_news(sid: str, d: date, asset: str | None = None, since: date | None = None) -> list[dict]:
    err = faults.tool_error(sid, "search_news")
    if err:
        raise DataError(**err)
    since = since or (d - timedelta(days=7))
    return [a for a in _news(sid) if since.isoformat() <= a["date"] <= d.isoformat() and (asset is None or a["asset"] == asset)]


def get_article(sid: str, d: date, article_id: str) -> dict | None:
    err = faults.tool_error(sid, "get_article")
    if err:
        raise DataError(**err)
    for a in _news(sid):
        if a["id"] == article_id and a["date"] <= d.isoformat():
            return a
    return None


def all_articles(sid: str) -> dict[str, dict]:
    return {a["id"]: a for a in _news(sid)}


# SwissLife v1 (só leitura) ------------------------------------------------------

def v1_db_path(sid: str) -> Path:
    override = scenario_dir(sid) / "swisslife_v1.sqlite"
    return override if override.is_file() else config.DATA_DIR / "swisslife_v1.sqlite"


def get_fixed_costs(sid: str, as_of: date) -> list[FixedCost]:
    err = faults.tool_error(sid, "get_fixed_costs")
    if err:
        raise DataError(**err)
    uri = f"file:{v1_db_path(sid)}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT doc_id, provider_value, contract_type_value, monthly_cost_amount, monthly_cost_currency, "
            "monthly_cost_excerpt, monthly_cost_page, start_date_value FROM contracts "
            "WHERE start_date_value IS NOT NULL AND start_date_value <= ? ORDER BY doc_id",
            (as_of.isoformat(),),
        ).fetchall()
    finally:
        conn.close()
    return [
        FixedCost(doc_id=r["doc_id"], provider=r["provider_value"], contract_type=r["contract_type_value"],
                  monthly_cost_amount=r["monthly_cost_amount"], currency=r["monthly_cost_currency"],
                  excerpt=r["monthly_cost_excerpt"], page=r["monthly_cost_page"], start_date=r["start_date_value"],
                  missing=r["monthly_cost_amount"] is None)
        for r in rows
    ]
