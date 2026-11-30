"""Specialists (v3): MarketIntel, RiskExposure and Strategy. Each one receives a TaskContract."""

from __future__ import annotations

import json

from sentinel.harness.runner import RunEnv, ServerPool, run_agent
from sentinel.schemas.contracts import TaskContract
from sentinel.schemas.reports import MarketReport, RiskReport, StrategyOutput

OUTPUTS = {"market_intel": MarketReport, "risk_exposure": RiskReport, "strategy": StrategyOutput}


def task_prompt(contract: TaskContract, header: str, extra: str = "") -> str:
    body = [header, f"\nTask {contract.task_id} — objective: {contract.objective}",
            f"Inputs: {json.dumps(contract.inputs, ensure_ascii=False, default=str)}",
            f"Allowed tools: {', '.join(contract.allowed_tools)}. Maximum steps: {contract.max_steps}."]
    if extra:
        body.append(extra)
    return "\n".join(body)


async def run_specialist(env: RunEnv, pool: ServerPool, contract: TaskContract, prompt: str):
    return await run_agent(env, pool, contract.agent, contract.agent, OUTPUTS[contract.agent], prompt, max_steps=contract.max_steps)
