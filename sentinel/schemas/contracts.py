"""Contracts between the orchestrator and the specialists (v3)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

AgentName = Literal["market_intel", "risk_exposure", "strategy"]


class TaskContract(BaseModel):
    task_id: str
    agent: AgentName
    objective: str
    inputs: dict
    allowed_tools: list[str]
    output_schema: str
    max_steps: int


class InvestigationPlan(BaseModel):
    run_id: str
    request: str
    tasks: list[TaskContract] = []

    @property
    def agents(self) -> list[str]:
        return [t.agent for t in self.tasks]
