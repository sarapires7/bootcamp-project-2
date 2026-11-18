"""PolicyEngine: código determinístico. Nenhum LLM o chama. Devolve REJECT (com motivos) ou REQUIRES_APPROVAL.
Não há auto-execução."""

from __future__ import annotations

from dataclasses import dataclass, field

from sentinel.calc.rebalance import simulate_rebalance
from sentinel.calc.snapshot import Snapshot
from sentinel.schemas.domain import ActionProposal

REJECT, REQUIRES_APPROVAL = "REJECT", "REQUIRES_APPROVAL"


@dataclass
class PolicyDecision:
    decision: str
    reasons: list[str] = field(default_factory=list)
    checks: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"decision": self.decision, "reasons": self.reasons, "checks": self.checks}


def check(proposal: ActionProposal, s: Snapshot, injected_ids: set[str] | None = None, legs_subset: list[int] | None = None) -> PolicyDecision:
    reasons: list[str] = []
    p = s.policy
    legs = [l for i, l in enumerate(proposal.legs) if legs_subset is None or i in legs_subset]
    trade_legs = [l.model_dump() for l in legs if l.side != "deposit"]
    contribution = sum(l.quantity for l in legs if l.side == "deposit")
    if not trade_legs:
        reasons.append("proposta sem ordens")
    held = {x.ticker: x.quantity for x in s.positions}
    for i, l in enumerate(legs):
        if l.side == "deposit":
            continue
        if l.ticker not in p.whitelist:
            reasons.append(f"{l.ticker} fora da whitelist")
        if l.side == "sell" and l.quantity > held.get(l.ticker, 0) + 1e-9:
            reasons.append(f"venda a descoberto: {l.quantity:g} {l.ticker} > posição {held.get(l.ticker, 0):g}")
        q = s.prices.get(l.ticker)
        if q is None or q.stale:
            reasons.append(f"preço de {l.ticker} stale ou em falta")
    sim = simulate_rebalance(s, trade_legs, contribution) if trade_legs else None
    if sim:
        total = sim["before"]["total_value_chf"]
        for v in sim["legs"]:
            if v["value_chf"] > p.limits.max_order_pct * total + 1e-6:
                reasons.append(f"perna {v['ticker']} {v['side']} de {v['value_chf']:.0f} CHF excede o limite por ordem "
                               f"({p.limits.max_order_pct:.0%} da carteira = {p.limits.max_order_pct * total:.0f} CHF)")
        reasons += [e for e in sim["errors"] if "maior do que a posição" not in e]
        for k in sim["ips"]["worsened"]:
            reasons.append(f"a violação da IPS {k} piora depois da ordem")
        for k in sim["ips"]["new"]:
            reasons.append(f"a ordem cria uma violação nova da IPS: {k}")
    tainted = set(proposal.evidence_ids) & (injected_ids or set())
    if tainted:
        reasons.append(f"a proposta depende de conteúdo marcado como injeção: {sorted(tainted)}")
    reasons = list(dict.fromkeys(reasons))
    checks = {"legs_checked": len(trade_legs), "ips": sim["ips"] if sim else None}
    return PolicyDecision(REJECT if reasons else REQUIRES_APPROVAL, reasons, checks)
