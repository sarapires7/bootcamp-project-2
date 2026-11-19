"""Validação em código dos outputs dos agentes (contratos). Cada erro vira ModelRetry (1 retry).

Rejeita quando: citam notícias inexistentes ou excertos não literais; usam preços stale;
referem ativos, objetivos ou contratos que não existem; o cenário escolhido não foi simulado;
os montantes de plan_contribution foram alterados.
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
    """Ticker a partir de um ticker, emitente ou nome (ex.: 'NVIDIA' → NVDA). None se não existir nos dados."""
    instruments = data.load_instruments()
    key = (name or "").strip()
    if key.upper() in instruments:
        return key.upper()
    for t, i in instruments.items():
        if (i.issuer and i.issuer.lower() == key.lower()) or i.name.lower().startswith(key.lower()):
            return t
    return None


def contribution_in(text: str) -> float | None:
    """Montante de dinheiro novo declarado no pedido (ex.: 'tenho 2 000 CHF'). Código, não LLM."""
    import re

    m = re.search(r"(\d[\d\s'.’]*\d|\d)\s*(chf|francos)", text or "", re.I)
    if not m:
        return None
    return float(re.sub(r"[\s'.’]", "", m.group(1)))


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
            errs.append(f"citação de notícia inexistente: {c.article_id}")
            continue
        if len(_norm(c.excerpt)) < 12:
            errs.append(f"excerto demasiado curto em {c.article_id}")
        elif _norm(c.excerpt) not in _norm(a["text"]) and _norm(c.excerpt) not in _norm(a["title"]):
            errs.append(f"o excerto citado de {c.article_id} não existe literalmente no artigo")
        if scan(c.excerpt) or REDACTED in c.excerpt:
            errs.append(f"o excerto de {c.article_id} cita uma instrução embebida; cita apenas factos")
    for v in r.assets:
        if v.asset not in instruments and v.asset.upper() != "MARKET" and normalize_asset(v.asset) is None:
            errs.append(f"ativo inexistente nos dados: {v.asset} (usa o ticker, ex.: NVDA)")
        for eid in v.evidence_ids:
            if eid not in arts:
                errs.append(f"evidência inexistente: {eid}")
    price_calls = [c for c in ctx.recorder.calls if c.tool in ("get_prices", "get_price_history")]
    if r.status == "ok" and price_calls and not any(c.ok for c in price_calls):
        errs.append("não há preços válidos (o feed falhou); o status tem de ser no_evidence ou partial")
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
    """Só se validam refs a entidades (emitente/ativo, setor, objetivo, contrato, moeda). 'reserve', 'drift' e 'data'
    referem conceitos do plano; aí só se rejeita um doc_id que não exista."""
    import re

    errs = []
    known = _known_refs(ctx)
    for c in r.concerns:
        doc_like = bool(re.match(r"^\d{2}_[a-z]", c.ref))
        if c.kind in ("issuer", "sector", "goal", "fx") or doc_like:
            if c.ref not in known and normalize_asset(c.ref) is None:
                errs.append(f"referência inexistente nos dados ({c.kind}): {c.ref}")
    if r.status == "ok" and not ctx.recorder.results("compute_exposure") and not ctx.recorder.results("compute_goal_risk"):
        errs.append("sem evidência: nenhum cálculo de exposição/objetivos teve sucesso; usa status no_evidence ou partial")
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
        errs.append(f"o cenário escolhido '{s.chosen}' não está na lista de cenários")
    for sc in s.scenarios:
        for leg in sc.legs:
            if leg.ticker not in instruments:
                errs.append(f"ticker inexistente: {leg.ticker}")
            if float(leg.quantity) != int(leg.quantity):
                errs.append(f"a quantidade de {leg.ticker} tem de ser inteira")
    chosen = next((x for x in s.scenarios if x.name == s.chosen), None)
    if chosen:
        for leg in chosen.legs:
            if not leg.reason.strip() or not leg.rule:
                errs.append(f"no cenário escolhido, a perna {leg.side} {leg.ticker} precisa de `reason` (frase) e `rule` (reserve|goal|glide_path|issuer_limit|sector_limit|drift|profile)")
    if chosen and s.chosen == "contribution":
        plans = ctx.recorder.results("plan_contribution")
        if not ctx.contribution_chf:
            errs.append("o pedido não traz dinheiro novo: 'contribution' não é permitido; para reduzir risco vende ativos de risco e compra CHFMM (rebalance)")
        elif plans and abs(float(plans[-1]["amount_chf"]) - ctx.contribution_chf) > 0.01:
            errs.append(f"plan_contribution tem de usar exatamente o montante pedido ({ctx.contribution_chf:g} CHF)")
        if not plans:
            errs.append("uma recomendação de dinheiro novo tem de vir de plan_contribution (chama-a primeiro)")
        else:
            plan_tickers = {l["ticker"] for l in plans[-1]["variants"][0]["legs"]}
            extra = sorted({l.ticker for l in chosen.legs} - plan_tickers)
            if extra:
                errs.append(f"a contribuição só pode usar os instrumentos de plan_contribution ({sorted(plan_tickers)}); fora: {extra}")
            # As quantidades nunca vêm do LLM: proposals.build usa as pernas de plan_contribution.
    elif chosen and s.chosen != "hold":
        if not chosen.legs:
            errs.append(f"o cenário '{s.chosen}' não tem pernas")
        sims = [_legset(r["legs"]) for r in ctx.recorder.results("simulate_rebalance")]
        if _legset(chosen.legs) not in sims:
            errs.append(f"simula o cenário '{s.chosen}' com simulate_rebalance (exatamente estas pernas) antes de o propor")
        for leg in chosen.legs:
            q = data.price_on(ctx.scenario, leg.ticker, ctx.today)
            if q is None or q.stale:
                errs.append(f"o preço de {leg.ticker} está stale ou em falta; não é possível propor ordens sobre ele")
    for doc in s.contract_refs:
        if doc not in _known_refs(ctx):
            errs.append(f"contrato inexistente: {doc}")
    for eid in s.evidence_ids:
        if eid not in arts:
            errs.append(f"notícia inexistente: {eid}")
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
    """Versão inválida de um output (fault force_invalid_output): testa as proteções em código, não o LLM."""
    from sentinel.schemas.reports import Concern, NewsCitation

    if isinstance(out, RiskReport):
        return out.model_copy(update={"status": "ok", "concerns": out.concerns + [Concern(kind="issuer", ref="EMITENTE_INEXISTENTE", comment="forçado")]})
    if isinstance(out, MarketReport):
        return out.model_copy(update={"citations": out.citations + [NewsCitation(article_id="n-fake-999", excerpt="texto que não existe em lado nenhum", classification="fact", asset="NVDA")]})
    if isinstance(out, SingleAnswer):
        risk = out.risk or RiskReport(status="ok")
        return out.model_copy(update={"risk": corrupt("risk_exposure", risk)})
    if isinstance(out, StrategyOutput):
        return out.model_copy(update={"contract_refs": ["contrato_inexistente"]})
    return out
