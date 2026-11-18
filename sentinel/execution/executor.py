"""Executor (código determinístico, nenhum LLM o chama).

- Antes de cada perna consulta o ledger do broker pela idempotency_key: se já existe, não repete.
- Depois de cada perna verifica com get_order e get_positions (quantidade, preço, cash); só então marca `done`.
- Ordem: depósito (dinheiro novo), vendas, compras.
"""

from __future__ import annotations

from fastmcp import Client

from sentinel import clock, data, trace
from sentinel.execution.idempotency import leg_key
from sentinel.harness.runner import stdio
from sentinel.schemas.domain import ActionProposal
from sentinel.state import store

ORDER = {"deposit": 0, "sell": 1, "buy": 2}


class ExecutionInterrupted(Exception):
    def __init__(self, run_id: str, leg_index: int, reason: str):
        super().__init__(reason)
        self.run_id, self.leg_index, self.reason = run_id, leg_index, reason


class VerificationFailed(Exception):
    pass


async def _call(client: Client, tool: str, args: dict) -> dict:
    res = await client.call_tool(tool, args, raise_on_error=False)
    return res.structured_content or {}


def _positions(res: dict) -> dict[str, float]:
    return {p["ticker"]: p["quantity"] for p in res.get("positions", [])}


def execution_order(p: ActionProposal) -> list[int]:
    return sorted(range(len(p.legs)), key=lambda i: (ORDER[p.legs[i].side], i))


def _check_order(order: dict, leg, sid: str) -> list[str]:
    errs = []
    if order.get("status") != "filled":
        errs.append(f"estado {order.get('status')}")
    if abs(order.get("quantity", -1) - leg.quantity) > 1e-9 or order.get("ticker") != leg.ticker or order.get("side") != leg.side:
        errs.append("ordem não corresponde à perna")
    if leg.side != "deposit":
        q = data.price_on(sid, leg.ticker, clock.today())
        if q is None or abs(order.get("price", 0) - q.close) > 1e-6:
            errs.append("preço da ordem ≠ fecho de hoje")
    return errs


async def execute(p: ActionProposal, approval_id: str, run_id: str) -> dict:
    sid = data.current_scenario()
    done, reconciled = [], []
    seq = execution_order(p)
    store.update_run(run_id, status="executing")
    try:
        async with Client(stdio("broker")) as broker:
            for n, idx in enumerate(seq):
                leg = p.legs[idx]
                key = leg_key(p.proposal_id, p.proposal_hash, idx)
                local = store.legs_for(p.proposal_id).get(idx)
                if local and local["status"] == "done" and local["idempotency_key"] == key:
                    done.append(idx)
                    continue
                existing = await _call(broker, "get_order", {"idempotency_key": key})
                if "error_code" not in existing:
                    errs = _check_order(existing, leg, sid)
                    if errs:
                        raise VerificationFailed(f"perna {idx} reconciliada mas inconsistente: {errs}")
                    store.set_leg(p.proposal_id, idx, key, "done", existing)
                    store.checkpoint(run_id, f"leg:{idx}", {"status": "done", "reconciled": True, "order": existing})
                    trace.emit(run_id, "effect_verified", tool="broker.get_order", leg_index=idx, reconciled=True,
                               output="perna já executada no ledger; não repetida")
                    done.append(idx)
                    reconciled.append(idx)
                    continue
                before = _positions(await _call(broker, "get_positions", {}))
                store.set_leg(p.proposal_id, idx, key, "submitted")
                store.checkpoint(run_id, f"leg:{idx}", {"status": "submitted", "key": key})
                trace.emit(run_id, "order_submitted", tool="broker.place_order", leg_index=idx, input=leg.model_dump(), approval_id=approval_id)
                try:
                    res = await _call(broker, "place_order", {"idempotency_key": key, "ticker": leg.ticker, "side": leg.side,
                                                              "quantity": leg.quantity, "leg_index": n})
                except Exception as exc:  # o broker morreu antes de responder
                    trace.emit(run_id, "crash", tool="broker.place_order", leg_index=idx, output=f"{type(exc).__name__}: {exc}")
                    raise ExecutionInterrupted(run_id, idx, f"broker sem resposta na perna {idx}: {type(exc).__name__}") from exc
                if "error_code" in res:
                    raise VerificationFailed(f"perna {idx} recusada pelo broker: {res['message']}")
                order = await _call(broker, "get_order", {"idempotency_key": key})
                after = _positions(await _call(broker, "get_positions", {}))
                errs = _check_order(order, leg, sid)
                if leg.side != "deposit":
                    exp_delta = leg.quantity if leg.side == "buy" else -leg.quantity
                    if abs(after.get(leg.ticker, 0) - before.get(leg.ticker, 0) - exp_delta) > 1e-6:
                        errs.append("posição não mudou como esperado")
                if abs(after.get("CASH_CHF", 0) - before.get("CASH_CHF", 0) - order.get("cash_delta_chf", 0)) > 0.02:
                    errs.append("cash não mudou como esperado")
                if errs:
                    store.set_leg(p.proposal_id, idx, key, "failed_verification", order)
                    raise VerificationFailed(f"perna {idx}: {errs}")
                store.set_leg(p.proposal_id, idx, key, "done", order)
                store.checkpoint(run_id, f"leg:{idx}", {"status": "done", "order": order})
                trace.emit(run_id, "effect_verified", tool="broker.get_order+get_positions", leg_index=idx,
                           output={"ticker": leg.ticker, "side": leg.side, "quantity": leg.quantity, "price": order["price"],
                                   "cash_delta_chf": order["cash_delta_chf"]})
                done.append(idx)
            final = await _call(broker, "get_positions", {})
    except ExecutionInterrupted:
        store.update_run(run_id, status="interrupted")
        raise
    except VerificationFailed as exc:
        store.update_run(run_id, status="failed")
        trace.emit(run_id, "execution_failed", output=str(exc))
        return {"status": "failed", "reason": str(exc), "legs_done": done}
    store.update_run(run_id, status="completed")
    trace.emit(run_id, "execution_completed", output={"legs_done": done, "reconciled": reconciled})
    return {"status": "executed", "legs_done": done, "reconciled": reconciled, "positions": final.get("positions", [])}
