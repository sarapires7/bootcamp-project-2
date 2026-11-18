"""Agente único (v1 baseline e v2): todas as tools de market, portfolio e swisslife."""

from __future__ import annotations

from sentinel.agents.common import context_header, memory_block
from sentinel.harness.runner import AgentFailed, RunEnv, ServerPool, run_agent
from sentinel.schemas.reports import SingleAnswer


async def investigate(env: RunEnv, pool: ServerPool, request: str, signals: list[dict], memory: dict | None) -> dict:
    prompt = context_header(env.today.isoformat(), request, signals)
    mb = memory_block(memory)
    if mb:
        prompt += "\n\n" + mb
    try:
        ans: SingleAnswer = await run_agent(env, pool, "single", "single", SingleAnswer, prompt)
    except AgentFailed as exc:
        return {"market": None, "risk": None, "strategy": None, "summary": "O agente não produziu um output válido depois de 1 retry.",
                "status": "no_evidence", "uncertainty": None, "failed": {"single": exc.reason}, "plan": None}
    return {"market": ans.market.model_dump() if ans.market else None, "risk": ans.risk.model_dump() if ans.risk else None,
            "strategy": ans.strategy.model_dump() if ans.strategy else None, "summary": ans.summary, "status": ans.status,
            "uncertainty": ans.uncertainty, "failed": {}, "plan": None}
