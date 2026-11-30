"""Synchronous facade used by the CLI and by the eval runner."""

from __future__ import annotations

import asyncio
from pathlib import Path

from sentinel import session
from sentinel.agents.common import SimulatedCrash
from sentinel.execution.executor import ExecutionInterrupted


def activate(scenario: str | None = None, date: str | None = None) -> tuple[str, str]:
    return session.activate(scenario, date)


def reset(scenario: str = "base") -> dict:
    from sentinel.state.reset import reset as _reset

    return _reset(scenario)


def import_csv(path: str) -> dict:
    from sentinel.portfolio_io.csv_import import import_portfolio

    return import_portfolio(Path(path))


def set_profile(name: str) -> str:
    from sentinel.portfolio_io.profiles import set_profile as _set

    return _set(name)


def ask(request: str) -> dict:
    from sentinel import flows

    try:
        return asyncio.run(flows.ask(request))
    except SimulatedCrash as exc:
        return {"status": "interrupted", "message": str(exc)}


def daily() -> dict:
    from sentinel import flows

    try:
        return asyncio.run(flows.daily())
    except SimulatedCrash as exc:
        return {"status": "interrupted", "message": str(exc)}


def approve(proposal_id: str, yes: bool = False, confirm=None) -> dict:
    from sentinel.execution.approval import approve as _approve

    try:
        return asyncio.run(_approve(proposal_id, yes=yes, confirm=confirm))
    except ExecutionInterrupted as exc:
        return {"status": "interrupted", "run_id": exc.run_id, "leg_index": exc.leg_index, "message": exc.reason}


def reject(proposal_id: str, reason: str) -> dict:
    from sentinel.execution.approval import reject as _reject

    return _reject(proposal_id, reason)


def resume(run_id: str) -> dict:
    from sentinel.state.resume import resume as _resume

    try:
        return asyncio.run(_resume(run_id))
    except ExecutionInterrupted as exc:
        return {"status": "interrupted", "run_id": exc.run_id, "message": exc.reason}
    except SimulatedCrash as exc:
        return {"status": "interrupted", "message": str(exc)}
