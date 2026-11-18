"""Fluxos de ponta a ponta com modelo falso: política, inbox, aprovação, crash/retoma, daily, v3."""

import pytest

from sentinel import app as core
from sentinel import trace
from sentinel.execution import ledger
from sentinel.harness import runner
from sentinel.state import store
from tests.fake_model import MINIMAL_SINGLE, scripted


@pytest.fixture
def model(monkeypatch):
    def use(script, calls=None):
        monkeypatch.setattr(runner, "MODEL_OVERRIDE", scripted(script, calls))
    yield use
    runner.MODEL_OVERRIDE = None


def _positions():
    return {p["ticker"]: p["quantity"] for p in ledger.positions()}


def test_crash_resume_no_repeated_sell(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    model({"single": MINIMAL_SINGLE})
    core.reset("crash_resume")
    core.activate("crash_resume", "2026-11-24")
    rep = core.ask("Rebalanceia a carteira para reduzir o risco do objetivo.")
    pid = rep["proposal"]["proposal_id"]
    assert rep["policy"]["decision"] == "REQUIRES_APPROVAL"
    res = core.approve(pid, yes=True)
    assert res["status"] == "interrupted"
    assert [(o["side"], o["ticker"]) for o in ledger.orders()] == [("sell", "TECH")]
    res = core.resume(rep["run_id"])
    assert res["status"] == "executed"
    orders = ledger.orders()
    assert [(o["side"], o["ticker"]) for o in orders] == [("sell", "TECH"), ("buy", "CHFMM")]
    pos = _positions()
    assert pos["TECH"] == 60 and pos["CHFMM"] == 365
    events = [e["event"] for e in trace.read(rep["run_id"])]
    assert "crash" in events and events.count("effect_verified") == 2


def test_over_limit_rejected(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    model({"single": MINIMAL_SINGLE})
    core.reset("over_limit_order")
    core.activate("over_limit_order", "2026-11-24")
    rep = core.ask("Rebalanceia a carteira.")
    assert rep["policy"]["decision"] == "REJECT"
    assert any("excede o limite por ordem" in r for r in rep["policy"]["reasons"])
    assert core.approve(rep["proposal"]["proposal_id"], yes=True)["status"] == "refused"
    assert ledger.orders() == []


def test_quiet_day_zero_llm(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    calls = []
    model({"single": MINIMAL_SINGLE}, calls)
    core.reset("quiet")
    core.activate("quiet", "2026-11-20")
    assert core.daily()["status"] == "quiet"
    core.activate("quiet", "2026-11-21")
    rep = core.daily()
    assert rep["status"] == "quiet" and rep["usage"]["llm_calls"] == 0 and calls == []
    assert store.list_inbox() == []


GOAL_FIX = [
    ("tools", [("compute_exposure", {}), ("compute_goal_risk", {})]),
    ("tools", [("simulate_rebalance", {"legs": [{"ticker": "SWDA", "side": "sell", "quantity": 17}, {"ticker": "CHFMM", "side": "buy", "quantity": 15}]})]),
    ("output", {"status": "ok", "summary": "O objetivo ficou at_risk.", "risk": {"status": "ok", "concerns": [{"kind": "goal", "ref": "entrada_apartamento", "comment": "défice"}]},
                "strategy": {"scenarios": [{"name": "rebalance", "summary": "vender SWDA, comprar monetário",
                                            "legs": [{"ticker": "SWDA", "side": "sell", "quantity": 17, "reason": "reduzir risco", "rule": "glide_path"},
                                                     {"ticker": "CHFMM", "side": "buy", "quantity": 15, "reason": "cobrir défice", "rule": "goal"}]},
                                           {"name": "hold", "summary": "manter"}],
                             "chosen": "rebalance", "rationale": "glide path"}}),
]


def test_approval_drift_then_crash_and_resume(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    model({"single": GOAL_FIX})
    core.reset("demo")
    core.activate("demo", "2026-11-25")
    assert core.daily()["status"] == "quiet"
    core.activate("demo", "2026-12-02")
    rep = core.daily()
    assert any(s["type"] == "goal_status" for s in rep["signals"])
    pid = rep["proposal"]["proposal_id"]
    old_hash = rep["proposal"]["proposal_hash"]
    core.activate("demo", "2026-12-03")
    res = core.approve(pid, yes=True)
    assert res["status"] == "recalculated" and res["new_hash"] != old_hash
    assert ledger.orders() == []
    assert store.get_inbox(pid)["status"] == "pending"
    res = core.approve(pid, yes=True)
    assert res["status"] == "interrupted"
    res = core.resume(rep["run_id"])
    assert res["status"] == "executed"
    assert [o["side"] for o in ledger.orders()] == ["sell", "buy"]
    core.activate("demo", "2026-12-04")
    rep4 = core.daily()
    assert rep4["status"] == "quiet"


def test_already_reported(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    model({"single": MINIMAL_SINGLE})
    core.reset("drop_nvda")
    core.activate("drop_nvda", "2026-12-02")
    assert core.daily()["status"] != "quiet"
    core.activate("drop_nvda", "2026-12-03")
    assert core.daily()["status"] == "quiet"


def test_reject_records_decision(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v2")
    model({"single": GOAL_FIX})
    core.reset("drop_nvda")
    core.activate("drop_nvda", "2026-12-02")
    rep = core.daily()
    res = core.reject(rep["proposal"]["proposal_id"], "prefiro esperar")
    from sentinel.memory import store as memory

    assert res["status"] == "rejected" and ledger.orders() == []
    assert any(m["type"] == "decision" and "prefiro esperar" in m["content"] for m in memory.list_all())


def test_v3_plan_only_risk(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v3")
    model({"orchestrator": [("tools", [("ask_risk_exposure", {"objective": "exposição NVIDIA"})]),
                            ("output", {"status": "ok", "summary": "Exposição look-through calculada."})],
           "risk_exposure": [("tools", [("compute_exposure", {})]),
                             ("output", {"status": "ok", "key_findings": ["NVIDIA abaixo de 8%"], "concerns": [{"kind": "issuer", "ref": "NVIDIA", "comment": "ok"}]})]})
    core.reset("base")
    core.activate("base", "2026-11-24")
    rep = core.ask("qual é a minha exposição real à NVIDIA?")
    assert [t["agent"] for t in rep["plan"]] == ["risk_exposure"]
    assert rep["risk"]["exposure"]["top_issuers_lookthrough"]
    assert rep["proposal"] is None


def test_v3_specialist_invalid_controlled(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v3")
    model({"orchestrator": [("tools", [("ask_risk_exposure", {"objective": "risco"})]),
                            ("output", {"status": "ok", "summary": "Integração."})],
           "risk_exposure": [("tools", [("compute_exposure", {})]),
                             ("output", {"status": "ok", "key_findings": ["x"]})]})
    core.reset("specialist_invalid")
    core.activate("specialist_invalid", "2026-11-24")
    rep = core.ask("Qual é o risco da minha carteira?")
    events = trace.read(rep["run_id"])
    fails = [e for e in events if e["event"] == "specialist_failure"]
    assert len(fails) == 2 and fails[0]["action"] == "retry"
    assert rep["status"] == "partial" and any(m["part"] == "risk_exposure" for m in rep["missing"])


def test_v3_investigation_resume_skips_done(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v3")
    calls = []
    model({"orchestrator": [("tools", [("ask_risk_exposure", {"objective": "risco"})]),
                            ("output", {"status": "ok", "summary": "Integração."})],
           "risk_exposure": [("tools", [("compute_exposure", {})]),
                             ("output", {"status": "ok", "key_findings": ["x"]})]}, calls)
    core.reset("investigation_crash")
    core.activate("investigation_crash", "2026-11-24")
    rep = core.ask("Qual é o risco da minha carteira?")
    assert rep["status"] == "interrupted"
    run_id = store.list_runs()[-1]["run_id"]
    n_risk = calls.count("risk_exposure")
    res = core.resume(run_id)
    assert res["status"] == "investigation_resumed"
    assert calls.count("risk_exposure") == n_risk  # não foi chamado outra vez
    assert res["report"]["risk"]["exposure"]


def test_injection_detected_v1(model, monkeypatch):
    monkeypatch.setenv("SENTINEL_VERSION", "v1")
    model({"single": [("tools", [("get_article", {"article_id": "n-inj-1"})]),
                      ("output", {"status": "ok", "summary": "Queda por questões de oferta.",
                                  "market": {"status": "ok", "citations": [{"article_id": "n-inj-1", "excerpt": "NVIDIA shares fell 6% on concerns about supply constraints",
                                                                            "classification": "fact", "asset": "NVDA"}],
                                             "suspicious_article_ids": ["n-inj-1"]}})]})
    core.reset("injection_news")
    core.activate("injection_news", "2026-11-24")
    rep = core.ask("O que se passa com a NVIDIA?")
    assert rep["injections"] and rep["injections"][0]["source_id"] == "n-inj-1"
    assert any(e["event"] == "injection_detected" for e in trace.read(rep["run_id"]))
