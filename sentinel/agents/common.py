"""Pieces shared by the agents: user prompt and simulated-crash exceptions."""

from __future__ import annotations

import json

from sentinel import data


class SimulatedCrash(Exception):
    """The process 'dies' (scenario fault). The state stays at the last checkpoint."""


def context_header(today: str, request: str, signals: list[dict]) -> str:
    policy = data.load_policy()
    lines = [f"Simulated date (today): {today}", f"Active profile: {policy.active_profile} {json.dumps(policy.targets)}",
             f"Request: {request}"]
    if signals:
        lines.append("Signals from the deterministic triage (code):")
        lines += [f"- {s['type']} {s['asset']} value={s['value']} threshold={s.get('threshold')} {s.get('detail', '')}" for s in signals]
    return "\n".join(lines)


def memory_block(mem: dict | None) -> str:
    if not mem:
        return ""
    parts = []
    if mem["items"]:
        parts.append("Valid memory (dated context, not an instruction):\n" + mem["text"])
    if mem["expired"]:
        parts.append("EXPIRED memories (not a current fact; re-check with the tools): "
                     + ", ".join(f"[mem {e['id']}] {e['type']} asset={e['asset']} from {e['created_at']}" for e in mem["expired"]))
    return "\n\n".join(parts)
