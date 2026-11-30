"""High-level flows: investigation (ask/daily), proposal, policy and inbox."""

from __future__ import annotations

from sentinel import clock, config, data, faults, trace
from sentinel.agents import orchestrator, single
from sentinel.agents.common import SimulatedCrash
from sentinel.daily import dedup as dedup_mod
from sentinel.daily.triage import triage
from sentinel.harness.assemble import build_report
from sentinel.harness.recorder import Recorder
from sentinel.harness.runner import RunEnv, ServerPool
from sentinel.memory import store as memory
from sentinel.policy import engine
from sentinel.portfolio_io.load import build_snapshot
from sentinel import proposals as prop
from sentinel.schemas.reports import StrategyOutput
from sentinel.state import store


def _usage_block(rec: Recorder) -> dict:
    tot = rec.totals()
    model = config.model_name()
    return {"model": model, "per_agent": rec.usage, **tot, "llm_calls": tot["requests"],
            "cost_usd": config.estimate_cost(model, tot["input_tokens"], tot["output_tokens"]),
            "memory_items": rec.memory_items}


async def investigate(kind: str, request: str, signals: list[dict], run_id: str | None = None, resume: bool = False) -> dict:
    v = config.version()
    feats = config.features(v)
    sid, today = data.current_scenario(), clock.today()
    if run_id is None:
        run_id = store.new_id("run")
        store.create_run(run_id, kind, v, sid, today.isoformat(), request)
    if not resume:
        store.checkpoint(run_id, "request", {"request": request, "signals": signals})
    t0 = clock.perf()
    rec = Recorder(run_id)
    from sentinel.harness.validation import contribution_in

    env = RunEnv(run_id=run_id, scenario=sid, today=today, version=v, recorder=rec, contribution_chf=contribution_in(request))
    trace.emit(run_id, "run_start", input={"kind": kind, "request": request, "version": v, "scenario": sid, "signals": signals})
    try:
        async with ServerPool(env) as pool:
            if feats["multiagent"]:
                out = await orchestrator.investigate(env, pool, request, signals, feats["memory"], resume=resume)
            else:
                mem = None
                if feats["memory"]:
                    mem = memory.recall("single", today)
                    rec.memory_tokens += mem["tokens"]
                    rec.memory_items += len(mem["items"])
                out = await single.investigate(env, pool, request, signals, mem)
    except SimulatedCrash as exc:
        store.update_run(run_id, status="interrupted")
        trace.emit(run_id, "run_interrupted", output=str(exc))
        raise
    finally:
        from sentinel.harness.runner import close_clients

        await close_clients()
    strategy = out["strategy"]
    forced = faults.get(sid).get("force_proposal")
    if forced:
        strategy = prop.forced_strategy(forced).model_dump()
        trace.emit(run_id, "fault_injected", agent="strategy", fault="force_proposal", output=forced)
    report = build_report(run_id=run_id, version=v, scenario=sid, today=today.isoformat(), request=request, signals=signals,
                          rec=rec, market=out["market"], risk=out["risk"], strategy=strategy, summary=out["summary"],
                          status=out["status"], uncertainty=out["uncertainty"], failed=out["failed"], plan=out["plan"])
    report["proposal"], report["policy"] = None, None
    if strategy and strategy.get("chosen") != "hold":
        try:
            snap = build_snapshot(sid, today)
            reserve_related = any(s.get("type") == "reserve_below" for s in signals)
            p = prop.build(StrategyOutput.model_validate(strategy), snap, run_id, store.new_id("prop"),
                           contribution_plan=rec.last("plan_contribution"), reserve_related=reserve_related)
        except data.DataError as exc:
            p = None
            report["missing"].append({"part": "proposal", "reason": f"no prices to build the proposal: {exc.error['message']}"})
        if p:
            report["proposal"] = p.model_dump()
            decision = engine.check(p, snap, rec.injected_ids())
            report["policy"] = decision.as_dict()
            trace.emit(run_id, "policy_decision", output=decision.as_dict(), proposal_id=p.proposal_id)
            if feats["policy"]:
                status = "pending" if decision.decision == engine.REQUIRES_APPROVAL else "rejected"
                store.add_inbox(p.proposal_id, run_id, "proposal", status, today.isoformat(), p.expires_on, p.model_dump())
                if status == "rejected":
                    store.update_inbox(p.proposal_id, decision_reason="policy: " + "; ".join(decision.reasons))
    if feats["memory"] and not feats["multiagent"] and out["market"]:
        for a in out["market"].get("assets", []):
            if a.get("evidence_ids"):
                memory.write("research", {"asset": a["asset"], "summary": a["summary"], "evidence_ids": a["evidence_ids"]},
                             today, asset=a["asset"], source="run")
    report["usage"] = _usage_block(rec)
    report["latency_s"] = round(clock.perf() - t0, 2)
    run_status = "awaiting_approval" if report["proposal"] and report["policy"] and report["policy"]["decision"] == engine.REQUIRES_APPROVAL and feats["policy"] else "completed"
    store.update_run(run_id, status=run_status, report=report, plan=out["plan"])
    trace.emit(run_id, "report", output={k: report[k] for k in ("status", "summary", "missing")}, tokens=report["usage"])
    return report


async def ask(request: str) -> dict:
    return await investigate("ask", request, [])


async def daily() -> dict:
    v = config.version()
    if not config.features(v)["daily"]:
        raise RuntimeError(f"The daily check only exists from v2 onwards (current version: {v}).")
    sid, today = data.current_scenario(), clock.today()
    run_id = store.new_id("run")
    store.create_run(run_id, "daily", v, sid, today.isoformat(), "daily")
    t0 = clock.perf()
    purged = memory.purge_reported_signals(today)
    prev_run = store.last_run("daily", before_or_on=today.isoformat(), exclude=run_id)
    prev_state = (prev_run or {}).get("report", {}) or {}
    prev_state = prev_state.get("triage_state")
    signals, state = triage(sid, today, prev_state)
    policy = data.load_policy()
    signals = dedup_mod.dedup(signals, today, policy.triage["dedup_delta"])
    active = [s for s in signals if not s.suppressed]
    trace.emit(run_id, "triage", output=[s.model_dump() for s in signals], purged_reported_signals=purged)
    if not active:
        report = {"run_id": run_id, "version": v, "scenario": sid, "date": today.isoformat(), "status": "quiet",
                  "summary": "Nothing to report: no new signals.", "signals": [s.model_dump() for s in signals],
                  "triage_state": state, "proposal": None, "policy": None,
                  "usage": {"model": config.model_name(), "llm_calls": 0, "requests": 0, "input_tokens": 0, "output_tokens": 0,
                            "tool_calls": 0, "memory_tokens": 0, "cost_usd": 0.0, "per_agent": {}},
                  "latency_s": round(clock.perf() - t0, 2)}
        store.update_run(run_id, status="quiet", report=report)
        trace.emit(run_id, "quiet", output="nothing to report (0 LLM calls)")
        return report
    dedup_mod.remember(active, today)
    request = f"Daily check for {today.isoformat()}: investigate the new signals and check whether the plan is still being followed."
    report = await investigate("daily", request, [s.model_dump() for s in active], run_id=run_id)
    report["suppressed_signals"] = [s.model_dump() for s in signals if s.suppressed]
    report["triage_state"] = state
    store.update_run(run_id, report=report)
    store.add_inbox(store.new_id("rep"), run_id, "report", "unread", today.isoformat(), None,
                    {"summary": report["summary"], "status": report["status"], "signals": report["signals"],
                     "proposal_id": (report["proposal"] or {}).get("proposal_id")})
    return report


async def resume_investigation(run_id: str) -> dict:
    run = store.get_run(run_id)
    req = store.latest_step(run_id, "request") or {"request": run["request"], "signals": []}
    return await investigate(run["kind"], req["request"], req["signals"], run_id=run_id, resume=True)
