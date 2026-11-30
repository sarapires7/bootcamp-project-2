"""`sentinel resume <run_id>`: reloads, re-validates approval and policy, reconciles with the broker
ledger (source of truth, not the checkpoint) and continues only the missing steps."""

from __future__ import annotations

from sentinel import clock, data, trace
from sentinel.execution.executor import execute
from sentinel.execution.idempotency import leg_key
from sentinel.execution import ledger
from sentinel.policy import engine
from sentinel.portfolio_io.load import build_snapshot
from sentinel.proposals import max_price_drift, proposal_hash
from sentinel.schemas.domain import ActionProposal
from sentinel.state import store


async def resume(run_id: str) -> dict:
    run = store.get_run(run_id)
    if not run:
        return {"status": "not_found"}
    today = clock.today().isoformat()
    approval = store.latest_step(run_id, "approval")
    if approval:
        item = store.get_inbox(approval["proposal_id"])
        p = ActionProposal.model_validate(item["payload"])
        reasons = []
        if approval["approved_on"] != today:
            reasons.append(f"the approval from {approval['approved_on']} is only valid on that day (today: {today})")
        if approval["proposal_hash"] != p.proposal_hash or proposal_hash(p) != p.proposal_hash:
            reasons.append("proposal hash differs from the approved one")
        if p.expires_on < today:
            reasons.append("proposal expired")
        # Reconciliation with the ledger (source of truth)
        status = {}
        for idx in range(len(p.legs)):
            o = ledger.order_by_key(leg_key(p.proposal_id, p.proposal_hash, idx))
            status[idx] = "filled" if o else "missing"
        remaining = [i for i, s in status.items() if s == "missing"]
        trace.emit(run_id, "resume", output={"ledger": status, "checkpoint": {i: l["status"] for i, l in store.legs_for(p.proposal_id).items()},
                                             "remaining": remaining})
        if not remaining:
            store.update_run(run_id, status="completed")
            return {"status": "nothing_to_do", "ledger": status}
        snap = build_snapshot(data.current_scenario(), clock.today())
        drift, drifts = max_price_drift(ActionProposal.model_validate({**p.model_dump(), "prices": approval["prices_snapshot"]}), snap)
        if drift > snap.policy.limits.max_price_drift:
            reasons.append(f"the price moved {drift:.1%} since the approval")
        decision = engine.check(p, snap, set(), legs_subset=remaining)
        trace.emit(run_id, "policy_decision", output=decision.as_dict(), stage="resume")
        if decision.decision == engine.REJECT:
            reasons += decision.reasons
        if reasons:
            trace.emit(run_id, "resume_refused", output=reasons)
            return {"status": "refused", "reasons": reasons, "ledger": status}
        result = await execute(p, approval["approval_id"], run_id)
        return {"status": result["status"], "ledger_before": status, "execution": result}
    if run["status"] in ("interrupted", "running"):
        from sentinel.flows import resume_investigation

        report = await resume_investigation(run_id)
        return {"status": "investigation_resumed", "report": report}
    return {"status": "nothing_to_do", "run_status": run["status"]}
