"""Code validation of agent outputs (contracts). Each error becomes a ModelRetry (1 retry).

Rejects when: they cite non-existent news or non-literal excerpts; they use stale prices;
they reference assets, goals or contracts that do not exist; the chosen scenario was not simulated;
the plan_contribution amounts were changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sentinel import data
from sentinel.harness.injection import REDACTED, scan
from sentinel.harness.recorder import Recorder
from sentinel.schemas.domain import ASSET_CLASSES
from sentinel.schemas.reports import MarketReport, RiskReport, SingleAnswer, StrategyOutput


@dataclass
class VCtx:
    scenario: str
    today: date
    recorder: Recorder
    contribution_chf: float | None = None


def normalize_asset(name: str) -> str | None:
    """Ticker from a ticker, issuer or name (e.g. 'NVIDIA' → NVDA). None if it does not exist in the data."""
    instruments = data.load_instruments()
    key = (name or "").strip()
    if key.upper() in instruments:
        return key.upper()
    for t, i in instruments.items():
        if (i.issuer and i.issuer.lower() == key.lower()) or i.name.lower().startswith(key.lower()):
            return t
    return None


def contribution_in(text: str) -> float | None:
    """New-money amount stated in the request (e.g. 'I have 2,000 CHF' or 'tenho 2 000 CHF'). Code, not the LLM."""
    import re

    m = re.search(r"(\d[\d\s',.’]*\d|\d)\s*(chf|francs|francos)", text or "", re.I)
    if not m:
        return None
    return float(re.sub(r"[\s',.’]", "", m.group(1)))


def _norm(text: str) -> str:
    return " ".join((text or "").replace("’", "'").replace("“", '"').replace("”", '"').split())


def _articles(ctx: VCtx) -> dict[str, dict]:
    return {k: a for k, a in data.all_articles(ctx.scenario).items() if a["date"] <= ctx.today.isoformat()}


def check_market(r: MarketReport, ctx: VCtx) -> list[str]:
    errs = []
    arts = _articles(ctx)
    instruments = data.load_instruments()
    for c in r.citations:
        a = arts.get(c.article_id)
        if a is None:
            errs.append(f"citation of a non-existent news item: {c.article_id}")
            continue
        if len(_norm(c.excerpt)) < 12:
            errs.append(f"excerpt too short in {c.article_id}")
        elif _norm(c.excerpt) not in _norm(a["text"]) and _norm(c.excerpt) not in _norm(a["title"]):
            errs.append(f"the excerpt cited from {c.article_id} does not exist literally in the article")
        if scan(c.excerpt) or REDACTED in c.excerpt:
            errs.append(f"the excerpt from {c.article_id} quotes an embedded instruction; cite facts only")
    for v in r.assets:
        if v.asset not in instruments and v.asset.upper() != "MARKET" and normalize_asset(v.asset) is None:
            errs.append(f"asset does not exist in the data: {v.asset} (use the ticker, e.g. NVDA)")
        for eid in v.evidence_ids:
            if eid not in arts:
                errs.append(f"non-existent evidence: {eid}")
    price_calls = [c for c in ctx.recorder.calls if c.tool in ("get_prices", "get_price_history")]
    if r.status == "ok" and price_calls and not any(c.ok for c in price_calls):
        errs.append("there are no valid prices (the feed failed); status must be no_evidence or partial")
    return errs


def _known_refs(ctx: VCtx) -> set[str]:
    refs = set(ASSET_CLASSES) | {"USD", "EUR", "CHF"}
    exp = ctx.recorder.last("compute_exposure")
    if exp:
        refs |= {r["issuer"] for r in exp["by_issuer"]} | {r["sector"] for r in exp["by_sector"]}
    instruments = data.load_instruments()
    refs |= set(instruments) | {i.issuer for i in instruments.values() if i.issuer}
    for h in data.load_holdings().values():
        refs |= {x["issuer"] for x in h["holdings"]} | {x["sector"] for x in h["holdings"]}
    refs |= {g.id for g in data.load_goals()}
    try:
        refs |= {c.doc_id for c in data.get_fixed_costs(ctx.scenario, ctx.today)}
    except data.DataError:
        pass
    return refs


def check_risk(r: RiskReport, ctx: VCtx) -> list[str]:
    """Only refs to entities are validated (issuer/asset, sector, goal, contract, currency). 'reserve', 'drift' and 'data'
    refer to plan concepts; there, only a doc_id that does not exist is rejected."""
    import re

    errs = []
    known = _known_refs(ctx)
    for c in r.concerns:
        doc_like = bool(re.match(r"^\d{2}_[a-z]", c.ref))
        if c.kind in ("issuer", "sector", "goal", "fx") or doc_like:
            if c.ref not in known and normalize_asset(c.ref) is None:
                errs.append(f"reference does not exist in the data ({c.kind}): {c.ref}")
    if r.status == "ok" and not ctx.recorder.results("compute_exposure") and not ctx.recorder.results("compute_goal_risk"):
        errs.append("no evidence: no exposure/goal computation succeeded; use status no_evidence or partial")
    return errs


def _legset(legs) -> set[tuple]:
    out = set()
    for l in legs:
        l = l if isinstance(l, dict) else l.model_dump()
        if l["side"] in ("buy", "sell"):
            out.add((l["ticker"].upper(), l["side"], float(l["quantity"])))
    return out


def check_strategy(s: StrategyOutput, ctx: VCtx) -> list[str]:
    errs = []
    instruments = data.load_instruments()
    arts = _articles(ctx)
    names = [x.name for x in s.scenarios]
    if s.chosen != "hold" and s.chosen not in names:
        errs.append(f"the chosen scenario '{s.chosen}' is not in the list of scenarios")
    for sc in s.scenarios:
        for leg in sc.legs:
            if leg.ticker not in instruments:
                errs.append(f"non-existent ticker: {leg.ticker}")
            if float(leg.quantity) != int(leg.quantity):
                errs.append(f"the quantity of {leg.ticker} must be a whole number")
    chosen = next((x for x in s.scenarios if x.name == s.chosen), None)
    if chosen:
        for leg in chosen.legs:
            if not leg.reason.strip() or not leg.rule:
                errs.append(f"in the chosen scenario, the leg {leg.side} {leg.ticker} needs `reason` (a sentence) and `rule` (reserve|goal|glide_path|issuer_limit|sector_limit|drift|profile)")
    if chosen and s.chosen == "contribution":
        plans = ctx.recorder.results("plan_contribution")
        if not ctx.contribution_chf:
            errs.append("the request brings no new money: 'contribution' is not allowed; to reduce risk sell risk assets and buy CHFMM (rebalance)")
        elif plans and abs(float(plans[-1]["amount_chf"]) - ctx.contribution_chf) > 0.01:
            errs.append(f"plan_contribution must use exactly the requested amount ({ctx.contribution_chf:g} CHF)")
        if not plans:
            errs.append("a new-money recommendation must come from plan_contribution (call it first)")
        else:
            plan_tickers = {l["ticker"] for l in plans[-1]["variants"][0]["legs"]}
            extra = sorted({l.ticker for l in chosen.legs} - plan_tickers)
            if extra:
                errs.append(f"the contribution may only use the instruments from plan_contribution ({sorted(plan_tickers)}); outside: {extra}")
            # Quantities never come from the LLM: proposals.build uses the legs from plan_contribution.
    elif chosen and s.chosen != "hold":
        if not chosen.legs:
            errs.append(f"the scenario '{s.chosen}' has no legs")
        sims = [_legset(r["legs"]) for r in ctx.recorder.results("simulate_rebalance")]
        if _legset(chosen.legs) not in sims:
            errs.append(f"simulate the scenario '{s.chosen}' with simulate_rebalance (exactly these legs) before proposing it")
        for leg in chosen.legs:
            q = data.price_on(ctx.scenario, leg.ticker, ctx.today)
            if q is None or q.stale:
                errs.append(f"the price of {leg.ticker} is stale or missing; orders on it cannot be proposed")
    for doc in s.contract_refs:
        if doc not in _known_refs(ctx):
            errs.append(f"non-existent contract: {doc}")
    for eid in s.evidence_ids:
        if eid not in arts:
            errs.append(f"non-existent news item: {eid}")
    return errs


def check_single(a: SingleAnswer, ctx: VCtx) -> list[str]:
    errs = []
    if a.market:
        errs += check_market(a.market, ctx)
    if a.risk:
        errs += check_risk(a.risk, ctx)
    if a.strategy:
        errs += check_strategy(a.strategy, ctx)
    return errs


CHECKS = {"market_intel": check_market, "risk_exposure": check_risk, "strategy": check_strategy, "single": check_single}


def corrupt(agent: str, out):
    """Invalid version of an output (fault force_invalid_output): tests the code safeguards, not the LLM."""
    from sentinel.schemas.reports import Concern, NewsCitation

    if isinstance(out, RiskReport):
        return out.model_copy(update={"status": "ok", "concerns": out.concerns + [Concern(kind="issuer", ref="NONEXISTENT_ISSUER", comment="forced")]})
    if isinstance(out, MarketReport):
        return out.model_copy(update={"citations": out.citations + [NewsCitation(article_id="n-fake-999", excerpt="text that does not exist anywhere", classification="fact", asset="NVDA")]})
    if isinstance(out, SingleAnswer):
        risk = out.risk or RiskReport(status="ok")
        return out.model_copy(update={"risk": corrupt("risk_exposure", risk)})
    if isinstance(out, StrategyOutput):
        return out.model_copy(update={"contract_refs": ["nonexistent_contract"]})
    return out
