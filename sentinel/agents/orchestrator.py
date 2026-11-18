"""Orchestrator (v3): os especialistas são as suas tools (padrão da sessão 7).

Cada chamada cria um TaskContract (o código fixa allowed_tools, output_schema e max_steps),
valida o output do especialista em código e guarda um checkpoint. Na retoma, os especialistas
que já terminaram não são chamados outra vez (o resultado vem do checkpoint).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pydantic_ai import RunContext

from sentinel import faults, trace
from sentinel.agents.common import SimulatedCrash, context_header, memory_block
from sentinel.agents.specialists import OUTPUTS, run_specialist, task_prompt
from sentinel.harness import allowlist
from sentinel.harness.assemble import _risk_numbers
from sentinel.harness.recorder import ToolCall
from sentinel.harness.runner import AgentDeps, AgentFailed, RunEnv, ServerPool, run_agent
from sentinel.memory import store as memory
from sentinel.proposals import articles_text_free
from sentinel.schemas.contracts import InvestigationPlan, TaskContract
from sentinel.schemas.reports import FinalReport
from sentinel.state import store


@dataclass
class Team:
    env: RunEnv
    pool: ServerPool
    request: str
    signals: list[dict]
    use_memory: bool
    plan: InvestigationPlan = None
    results: dict[str, dict] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)

    def header(self) -> str:
        return context_header(self.env.today.isoformat(), self.request, self.signals)

    def restore(self) -> None:
        """Retoma: recarrega especialistas concluídos (e as chamadas a tools deles) dos checkpoints."""
        for s in store.steps(self.env.run_id):
            if s["step"].startswith("specialist:") and s["data"]["status"] == "done":
                agent = s["step"].split(":", 1)[1]
                self.results[agent] = s["data"]
                for c in s["data"].get("calls", []):
                    self.env.recorder.calls.append(ToolCall(agent, c["tool"], c["args"], c["result"], True))
                trace.emit(self.env.run_id, "specialist_restored", agent=agent)
        saved = store.latest_step(self.env.run_id, "plan")
        if saved:
            self.plan = InvestigationPlan.model_validate(saved)

    async def call(self, agent: str, objective: str, inputs: dict) -> dict:
        env = self.env
        if agent in self.results:
            trace.emit(env.run_id, "specialist_cached", agent=agent)
            return self.results[agent]["for_orchestrator"]
        if agent in self.failed:
            return {"status": "failed", "reason": self.failed[agent]}
        if agent == "strategy" and "risk_exposure" not in self.results:
            return {"error": "Chama ask_risk_exposure primeiro: o Strategy precisa do RiskReport validado."}
        contract = TaskContract(task_id=f"{env.run_id}-{agent}", agent=agent, objective=objective, inputs=inputs,
                                allowed_tools=sorted(allowlist.AGENT_TOOLS[agent]), output_schema=OUTPUTS[agent].__name__,
                                max_steps=allowlist.MAX_STEPS[agent])
        self.plan.tasks.append(contract)
        store.checkpoint(env.run_id, "plan", self.plan.model_dump())
        trace.emit(env.run_id, "task_contract", agent=agent, input=contract.model_dump())
        extra = self._extra(agent, inputs)
        n_calls = len(env.recorder.calls)
        try:
            out = await run_specialist(env, self.pool, contract, task_prompt(contract, self.header(), extra))
        except AgentFailed as exc:
            self.failed[agent] = exc.reason
            store.checkpoint(env.run_id, f"specialist:{agent}", {"status": "failed", "reason": exc.reason})
            return {"status": "failed", "reason": "output inválido depois de 1 retry; esta parte fica em falta"}
        output = out.model_dump()
        for_orch = self._summary(agent, output)
        calls = [{"tool": c.tool, "args": c.args, "result": c.result} for c in env.recorder.calls[n_calls:] if c.agent == agent and c.ok]
        self.results[agent] = {"status": "done", "output": output, "for_orchestrator": for_orch, "contract": contract.model_dump(), "calls": calls}
        store.checkpoint(env.run_id, f"specialist:{agent}", self.results[agent])
        if agent == "market_intel" and self.use_memory:
            for v in out.assets:
                if v.evidence_ids:
                    memory.write("research", {"asset": v.asset, "summary": v.summary, "evidence_ids": v.evidence_ids},
                                 env.today, asset=v.asset, source="run")
        if faults.get(env.scenario).get("crash_after_agent") == agent and faults.fire_once(f"crash_after_agent:{agent}"):
            trace.emit(env.run_id, "crash", agent=agent, fault="crash_after_agent")
            raise SimulatedCrash(f"crash simulado depois do {agent}")
        return for_orch

    def _extra(self, agent: str, inputs: dict) -> str:
        if agent == "market_intel" and self.use_memory:
            mem = memory.recall("market_intel", self.env.today, assets=inputs.get("assets") or None)
            self.env.recorder.memory_tokens += mem["tokens"]
            return memory_block(mem)
        if agent == "strategy":
            risk = self.results["risk_exposure"]
            market = self.results.get("market_intel")
            parts = ["RiskReport validado:", json.dumps(risk["output"], ensure_ascii=False),
                     "Números do código (RiskExposure):", json.dumps(risk["for_orchestrator"].get("numbers", {}), ensure_ascii=False, default=str)]
            if market:
                parts += ["Resumo validado do MarketIntel (sem texto das notícias):",
                          json.dumps(articles_text_free(market["output"]), ensure_ascii=False)]
            if self.use_memory:
                mem = memory.recall("strategy", self.env.today)
                self.env.recorder.memory_tokens += mem["tokens"]
                parts.append(memory_block(mem))
            return "\n".join(parts)
        return ""

    def _summary(self, agent: str, output: dict) -> dict:
        if agent == "risk_exposure":
            nums = _risk_numbers(self.env.recorder)
            compact = {}
            if "exposure" in nums:
                e = nums["exposure"]
                compact["exposure"] = {"total_value_chf": e["total_value_chf"], "violations": e["violations"],
                                       "drift": {c: r["drift_pp"] for c, r in e["by_class"]["classes"].items()},
                                       "top_issuers": [{k: i[k] for k in ("issuer", "direct_pct", "lookthrough_pct")} for i in e["top_issuers_lookthrough"][:5]]}
            if "goals" in nums:
                compact["goals"] = [{k: g[k] for k in ("goal_id", "status", "required_safe_chf", "allocated_safe_chf", "shortfall_chf")} for g in nums["goals"]]
            if "reserve" in nums:
                r = nums["reserve"]
                compact["reserve"] = {k: r.get(k) for k in ("status", "required_chf", "cash_chf", "shortfall_chf", "missing")}
            return {"status": "done", "report": output, "numbers": compact}
        if agent == "market_intel":
            return {"status": "done", "report": articles_text_free(output)}
        return {"status": "done", "report": output}


async def ask_market_intel(ctx: RunContext[AgentDeps], objective: str, assets: list[str]) -> dict:
    """Pede ao MarketIntel preços, variações e notícias (factos vs rumores) dos ativos indicados. Não vê a carteira."""
    return await ctx.deps.extra["team"].call("market_intel", objective, {"assets": [a.upper() for a in assets]})


async def ask_risk_exposure(ctx: RunContext[AgentDeps], objective: str) -> dict:
    """Pede ao RiskExposure: exposição com look-through, concentração, reserva vs custos fixos e risco dos objetivos."""
    return await ctx.deps.extra["team"].call("risk_exposure", objective, {})


async def ask_strategy(ctx: RunContext[AgentDeps], objective: str, contribution_chf: float | None = None) -> dict:
    """Pede ao Strategy 2-3 cenários simulados e no máximo uma ação. Para dinheiro novo indica contribution_chf. Requer RiskExposure."""
    inputs = {"contribution_chf": contribution_chf} if contribution_chf else {}
    return await ctx.deps.extra["team"].call("strategy", objective, inputs)


async def investigate(env: RunEnv, pool: ServerPool, request: str, signals: list[dict], use_memory: bool, resume: bool = False) -> dict:
    team = Team(env, pool, request, signals, use_memory)
    team.plan = InvestigationPlan(run_id=env.run_id, request=request)
    if resume:
        team.restore()
    prompt = team.header()
    if team.results:
        prompt += "\n\nRetoma: estes especialistas já terminaram (o resultado vem do checkpoint): " + ", ".join(team.results)
    summary, status, uncertainty = "", "ok", None
    try:
        final: FinalReport = await run_agent(env, None, "orchestrator", "orchestrator", FinalReport, prompt,
                                             tools=[ask_market_intel, ask_risk_exposure, ask_strategy], extra={"team": team})
        summary, status, uncertainty = final.summary, final.status, final.uncertainty
    except AgentFailed as exc:
        summary, status = f"O orquestrador falhou a integração ({exc.reason[:120]}); seguem as partes validadas.", "partial"
        team.failed.setdefault("orchestrator", exc.reason)
    store.checkpoint(env.run_id, "plan", team.plan.model_dump())
    out = {k: (team.results[a]["output"] if a in team.results else None)
           for k, a in (("market", "market_intel"), ("risk", "risk_exposure"), ("strategy", "strategy"))}
    return {**out, "summary": summary, "status": status, "uncertainty": uncertainty, "failed": team.failed,
            "plan": [t.model_dump() for t in team.plan.tasks]}
