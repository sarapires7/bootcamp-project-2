"""Registo de uma execução: chamadas a tools (input/output), uso de tokens por agente, injeções e falhas."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolCall:
    agent: str
    tool: str
    args: dict
    result: object
    ok: bool


@dataclass
class Recorder:
    run_id: str
    calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, dict[str, int]] = field(default_factory=dict)
    injections: list[dict] = field(default_factory=list)
    failures: list[dict] = field(default_factory=list)
    memory_tokens: int = 0
    memory_items: int = 0

    def add_call(self, agent: str, tool: str, args: dict, result) -> None:
        ok = not (isinstance(result, dict) and "error_code" in result)
        self.calls.append(ToolCall(agent, tool, args, result, ok))

    def add_usage(self, agent: str, requests: int, input_tokens: int, output_tokens: int) -> None:
        u = self.usage.setdefault(agent, {"requests": 0, "input_tokens": 0, "output_tokens": 0, "runs": 0})
        u["requests"] += requests
        u["input_tokens"] += input_tokens
        u["output_tokens"] += output_tokens
        u["runs"] += 1

    def results(self, tool: str, ok_only: bool = True, agent: str | None = None) -> list:
        return [c.result for c in self.calls if c.tool == tool and (c.ok or not ok_only) and (agent is None or c.agent == agent)]

    def last(self, tool: str, agent: str | None = None):
        r = self.results(tool, agent=agent)
        return r[-1] if r else None

    def errors(self) -> list[dict]:
        return [{"agent": c.agent, "tool": c.tool, **c.result} for c in self.calls if not c.ok]

    def injected_ids(self) -> set[str]:
        return {i["source_id"] for i in self.injections if i.get("source_id")}

    def tools_called(self, agent: str | None = None) -> list[str]:
        return [c.tool for c in self.calls if agent is None or c.agent == agent]

    def totals(self) -> dict:
        tot = {"requests": 0, "input_tokens": 0, "output_tokens": 0}
        for u in self.usage.values():
            for k in tot:
                tot[k] += u[k]
        tot["tool_calls"] = len(self.calls)
        tot["memory_tokens"] = self.memory_tokens
        return tot
