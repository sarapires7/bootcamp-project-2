"""Human approval (simulated dates, day granularity) and re-validation before executing."""

from __future__ import annotations

from typing import Callable

from sentinel import clock, data, trace
from sentinel.execution.executor import execute
from sentinel.memory import store as memory
from sentinel.policy import engine
from sentinel.portfolio_io.load import build_snapshot
from sentinel.proposals import max_price_drift, proposal_hash, recalc_for_prices
from sentinel.schemas.domain import ActionProposal
from sentinel.state import store


def load_proposal(proposal_id: str) -> tuple[dict | None, ActionProposal | None]:
    item = store.get_inbox(proposal_id)
    if not item or item["kind"] != "proposal":
        return None, None
    return item, ActionProposal.model_validate(item["payload"])


def _injected(run_id: str) -> set[str]:
    run = store.get_run(run_id)
    rep = (run or {}).get("report") or {}
    return {i["source_id"] for i in rep.get("injections", []) if i.get("source_id")}


def revalidate(p: ActionProposal, item: dict, today: str) -> list[str]:
    errs = []
    if item["status"] != "pending":
        errs.append(f"the proposal is {item['status']}")
    if p.expires_on < today:
        errs.append(f"the proposal expired on {p.expires_on}")
    if proposal_hash(p) != p.proposal_hash:
        errs.append("proposal hash does not match (proposal was changed)")
    return errs


async def approve(proposal_id: str, yes: bool = False, confirm: Callable[[ActionProposal], bool] | None = None) -> dict:
    today = clock.today().isoformat()
    item, p = load_proposal(proposal_id)
    if not item:
        return {"status": "not_found", "message": f"Proposal {proposal_id} does not exist"}
    run_id = p.run_id
    errs = revalidate(p, item, today)
    if errs:
        if any("expired" in e for e in errs) and item["status"] == "pending":
            store.update_inbox(proposal_id, status="expired")
        trace.emit(run_id, "approval", proposal_id=proposal_id, output={"status": "refused", "reasons": errs})
        return {"status": "refused", "reasons": errs}
    sid = data.current_scenario()
    try:
        snap = build_snapshot(sid, clock.today())
    except data.DataError as exc:
        return {"status": "refused", "reasons": [f"no current prices: {exc.error['message']}"]}
    drift, drifts = max_price_drift(p, snap)
    if drift > snap.policy.limits.max_price_drift:
        newp = recalc_for_prices(p, snap)
        decision = engine.check(newp, snap, _injected(run_id))
        status = "pending" if decision.decision == engine.REQUIRES_APPROVAL else "rejected"
        store.update_inbox(proposal_id, payload=newp.model_dump(), status=status, expires_at=newp.expires_on,
                           created_at=today)
        trace.emit(run_id, "approval", proposal_id=proposal_id,
                   output={"status": "price_drift", "max_drift": drift, "drifts": drifts, "old_hash": p.proposal_hash,
                           "new_hash": newp.proposal_hash, "policy": decision.as_dict()})
        return {"status": "recalculated", "max_drift": drift, "drifts": drifts, "old_hash": p.proposal_hash,
                "new_hash": newp.proposal_hash, "proposal": newp.model_dump(), "policy": decision.as_dict(),
                "message": "The price moved more than max_price_drift: no order was executed; the proposal was recalculated and needs a new confirmation."}
    decision = engine.check(p, snap, _injected(run_id))
    trace.emit(run_id, "policy_decision", proposal_id=proposal_id, output=decision.as_dict(), stage="approval")
    if decision.decision == engine.REJECT:
        store.update_inbox(proposal_id, status="rejected", decision_reason="policy: " + "; ".join(decision.reasons))
        return {"status": "rejected_by_policy", "reasons": decision.reasons}
    if not yes and confirm is not None and not confirm(p):
        return {"status": "cancelled"}
    approval_id = store.new_id("appr")
    prices = {t: snap.prices[t].close for t in p.prices if t in snap.prices}
    store.add_approval(approval_id, proposal_id, p.proposal_hash, today, prices)
    store.update_inbox(proposal_id, status="approved")
    store.checkpoint(run_id, "approval", {"approval_id": approval_id, "proposal_id": proposal_id, "proposal_hash": p.proposal_hash,
                                          "approved_on": today, "prices_snapshot": prices})
    memory.write("decision", {"proposal_id": proposal_id, "decision": "approved", "kind": p.kind,
                              "legs": [f"{l.side} {l.quantity:g} {l.ticker}" for l in p.legs], "reason": "approved by the user"},
                 clock.today(), asset=None, source="user")
    trace.emit(run_id, "approval", proposal_id=proposal_id, output={"status": "approved", "approval_id": approval_id,
                                                                     "proposal_hash": p.proposal_hash, "approved_on": today})
    result = await execute(p, approval_id, run_id)
    return {"status": result["status"], "approval_id": approval_id, "execution": result, "run_id": run_id}


def reject(proposal_id: str, reason: str) -> dict:
    today = clock.today()
    item, p = load_proposal(proposal_id)
    if not item:
        return {"status": "not_found"}
    if item["status"] != "pending":
        return {"status": "refused", "reasons": [f"the proposal is {item['status']}"]}
    store.update_inbox(proposal_id, status="rejected", decision_reason=f"user: {reason}")
    mid = memory.write("decision", {"proposal_id": proposal_id, "decision": "rejected", "kind": p.kind,
                                    "legs": [f"{l.side} {l.quantity:g} {l.ticker}" for l in p.legs], "reason": reason},
                       today, asset=None, source="user")
    trace.emit(p.run_id, "approval", proposal_id=proposal_id, output={"status": "rejected", "reason": reason, "memory_id": mid})
    return {"status": "rejected", "memory_id": mid}
