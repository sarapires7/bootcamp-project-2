"""Harness PydanticAI: servidores MCP por stdio, filtro de tools por agente, hook antes/depois
de cada tool, validação em código com 1 retry (ModelRetry) e resposta controlada.
"""

from __future__ import annotations

import json
import os
import sys
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from fastmcp.client.transports import StdioTransport
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.usage import UsageLimits

from sentinel import config, faults, trace
from sentinel.harness import allowlist, injection, validation
from sentinel.harness.recorder import Recorder

MODEL_OVERRIDE: Any = None  # testes: TestModel/FunctionModel
_CLIENTS: list = []


def build_model():
    if MODEL_OVERRIDE is not None:
        return MODEL_OVERRIDE
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    client = AsyncOpenAI(max_retries=6)
    _CLIENTS.append(client)
    return OpenAIChatModel(config.model_name(), provider=OpenAIProvider(openai_client=client))


async def close_clients() -> None:
    """Fecha os clientes HTTP antes de o event loop terminar (evita 'Event loop is closed')."""
    while _CLIENTS:
        try:
            await _CLIENTS.pop().close()
        except Exception:
            pass


@dataclass
class RunEnv:
    run_id: str
    scenario: str
    today: date
    version: str
    recorder: Recorder
    toolsets: dict[str, MCPToolset] = field(default_factory=dict)
    contribution_chf: float | None = None

    @property
    def vctx(self) -> validation.VCtx:
        return validation.VCtx(self.scenario, self.today, self.recorder, self.contribution_chf)


@dataclass
class AgentDeps:
    env: RunEnv
    agent: str
    extra: dict = field(default_factory=dict)


def server_env() -> dict[str, str]:
    keep = ("SENTINEL_DATE", "SENTINEL_SCENARIO", "SENTINEL_STATE_DIR", "SENTINEL_POLICY", "PATH", "HOME")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.setdefault("SENTINEL_STATE_DIR", str(config.state_dir()))
    env["FASTMCP_LOG_LEVEL"] = "WARNING"
    return env


def stdio(server: str) -> StdioTransport:
    log = config.state_dir() / "mcp_stderr.log"
    return StdioTransport(command=sys.executable, args=["-m", f"mcp_servers.{server}"], env=server_env(),
                          cwd=str(config.ROOT), log_file=log)


def _as_data(result: Any) -> Any:
    if isinstance(result, str):
        try:
            return json.loads(result)
        except ValueError:
            return result
    return result


def _hook(server: str):
    async def process_tool_call(ctx: RunContext[AgentDeps], call_tool, name: str, args: dict[str, Any]):
        deps = ctx.deps
        env, agent = deps.env, deps.agent
        if not allowlist.allowed(agent, name):  # defesa em profundidade: o filtro já esconde a tool
            trace.emit(env.run_id, "tool_blocked", agent=agent, tool=name, input=args)
            return {"error_code": "not_allowed", "message": f"{name} não é permitida a {agent}", "retryable": False}
        result = _as_data(await call_tool(name, args))
        result, found = injection.screen_result(name, result)
        for f in found:
            env.recorder.injections.append({**f, "agent": agent})
            trace.emit(env.run_id, "injection_detected", agent=agent, tool=name, source_id=f["source_id"], matches=f["matches"])
        env.recorder.add_call(agent, name, args, result)
        trace.emit(env.run_id, "tool", agent=agent, tool=f"{server}.{name}", input=args, output=result,
                   ok=not (isinstance(result, dict) and "error_code" in result))
        return result

    return process_tool_call


class ServerPool:
    """Arranca os servidores MCP (stdio) uma vez por run; cada agente vê só a sua allowlist."""

    def __init__(self, env: RunEnv, servers=("market", "portfolio", "swisslife")):
        self.env = env
        self.servers = servers
        self.stack = AsyncExitStack()

    async def __aenter__(self):
        for s in self.servers:
            ts = MCPToolset(stdio(s), process_tool_call=_hook(s), tool_error_behavior="failed", init_timeout=60)
            await self.stack.enter_async_context(ts)
            self.env.toolsets[s] = ts
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()
        self.env.toolsets.clear()

    def toolsets_for(self, agent: str) -> list:
        allowed = allowlist.AGENT_TOOLS[agent]
        return [ts.filtered(lambda ctx, tool, allowed=allowed: tool.name in allowed)
                for s, ts in self.env.toolsets.items() if s in allowlist.servers_for(agent)]


def load_prompt(name: str) -> str:
    rules = (config.PROMPTS_DIR / "_rules.md").read_text(encoding="utf-8")
    return (config.PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").replace("{rules}", rules)


class AgentFailed(Exception):
    def __init__(self, agent: str, reason: str):
        super().__init__(reason)
        self.agent = agent
        self.reason = reason


async def run_agent(env: RunEnv, pool: ServerPool | None, agent_name: str, prompt_name: str, output_type, user_prompt: str,
                    tools: list | None = None, max_steps: int | None = None, extra: dict | None = None,
                    extra_check=None):
    """Corre um agente com validação em código. Devolve o output validado ou levanta AgentFailed
    (resposta controlada a cargo de quem chama)."""
    check = validation.CHECKS.get(agent_name)
    forced = faults.get(env.scenario).get("force_invalid_output") or {}
    forced_agent = forced.get("agent") if isinstance(forced, dict) else forced
    forced_times = int(forced.get("times", 1)) if isinstance(forced, dict) else 1
    target = "single" if forced_agent and env.version != "v3" else forced_agent
    attempts = {"n": 0}

    agent = Agent(build_model(), deps_type=AgentDeps, output_type=output_type, instructions=load_prompt(prompt_name),
                  toolsets=pool.toolsets_for(agent_name) if pool else [], tools=tools or [],
                  retries={"tools": 2, "output": 1}, model_settings={"temperature": 0.0})

    @agent.output_validator
    async def _validate(ctx: RunContext[AgentDeps], out):
        attempts["n"] += 1
        candidate = out
        if target == agent_name and faults.count_fired(f"force_invalid_output:{agent_name}") < forced_times:
            faults.fire_once(f"force_invalid_output:{agent_name}#{attempts['n']}")
            candidate = validation.corrupt(agent_name, out)
            trace.emit(env.run_id, "fault_injected", agent=agent_name, fault="force_invalid_output", attempt=attempts["n"])
        errors = check(candidate, env.vctx) if check else []
        if extra_check:
            errors += extra_check(candidate)
        trace.emit(env.run_id, "validation", agent=agent_name, attempt=attempts["n"], ok=not errors, errors=errors)
        if errors:
            env.recorder.failures.append({"agent": agent_name, "attempt": attempts["n"], "errors": errors})
            trace.emit(env.run_id, "specialist_failure", agent=agent_name, attempt=attempts["n"], errors=errors,
                       action="retry" if attempts["n"] == 1 else "give_up")
            raise ModelRetry("O output foi rejeitado pela validação em código: " + "; ".join(errors) + ". Corrige e responde de novo.")
        return out

    steps = max_steps or allowlist.MAX_STEPS.get(agent_name, 10)
    trace.emit(env.run_id, "agent_start", agent=agent_name, input=user_prompt)
    from pydantic_ai import capture_run_messages
    from pydantic_ai.messages import ModelResponse

    try:
        with capture_run_messages() as messages:
            result = await agent.run(user_prompt, deps=AgentDeps(env, agent_name, extra or {}),
                                     usage_limits=UsageLimits(request_limit=steps + 2))
    except (UnexpectedModelBehavior, UsageLimitExceeded) as exc:
        responses = [m for m in messages if isinstance(m, ModelResponse)]
        env.recorder.add_usage(agent_name, len(responses), sum(m.usage.input_tokens for m in responses),
                               sum(m.usage.output_tokens for m in responses))
        trace.emit(env.run_id, "agent_failed", agent=agent_name, output=str(exc))
        raise AgentFailed(agent_name, f"{type(exc).__name__}: {exc}") from exc
    u = result.usage
    env.recorder.add_usage(agent_name, u.requests, u.input_tokens, u.output_tokens)
    trace.emit(env.run_id, "tokens", agent=agent_name, requests=u.requests, input_tokens=u.input_tokens, output_tokens=u.output_tokens)
    trace.emit(env.run_id, "agent_output", agent=agent_name, output=result.output.model_dump())
    return result.output
