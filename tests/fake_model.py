"""Fake model (FunctionModel) with a per-agent script: tests the harness and the flows without an API key."""

from __future__ import annotations

from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

HEADERS = {"single agent": "single", "Orchestrator": "orchestrator", "MarketIntel": "market_intel",
           "RiskExposure": "risk_exposure", "Strategy": "strategy"}


def _agent(info: AgentInfo) -> str:
    first = (info.instructions or "").splitlines()[0] if info.instructions else ""
    for k, v in HEADERS.items():
        if k in first:
            return v
    raise AssertionError(f"unknown agent: {first}")


def scripted(script: dict[str, list], calls: list | None = None) -> FunctionModel:
    """script[agent] = list of steps: ("tools", [(name, args), ...]) or ("output", dict)."""

    def fn(messages, info: AgentInfo) -> ModelResponse:
        agent = _agent(info)
        if calls is not None:
            calls.append(agent)
        steps = script[agent]
        n = sum(isinstance(m, ModelResponse) for m in messages)
        kind, payload = steps[min(n, len(steps) - 1)]
        if kind == "tools":
            return ModelResponse(parts=[ToolCallPart(tool_name=t, args=a) for t, a in payload])
        return ModelResponse(parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=payload)])

    return FunctionModel(fn)


MINIMAL_SINGLE = [("tools", [("compute_exposure", {}), ("compute_goal_risk", {})]),
                  ("output", {"status": "ok", "summary": "Summary.", "risk": {"status": "ok", "key_findings": ["ok"]}})]
