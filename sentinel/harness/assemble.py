"""Montagem do relatório final pelo código: os campos numéricos vêm dos resultados das tools
registados pelo harness; o agente só contribui com interpretação e escolhas."""

from __future__ import annotations

from sentinel.harness.recorder import Recorder

DISCLAIMER = ("As recomendações seguem só as regras definidas pelo utilizador (perfil, objetivos, reserva, whitelist). "
              "Não são previsões de mercado nem aconselhamento financeiro.")


def _market_numbers(rec: Recorder) -> dict:
    prices, stale = {}, []
    for res in rec.results("get_prices"):
        for q in res.get("prices", []):
            if q["stale"]:
                stale.append(q["ticker"])
            else:
                prices[q["ticker"]] = {"close": q["close"], "currency": q["currency"], "date": q["date"]}
    moves = {}
    for res in rec.results("get_price_history"):
        if res.get("any_stale"):
            stale.append(res["ticker"])
            continue
        moves[res["ticker"]] = res["change_pct"]
    for t in stale:
        prices.pop(t, None)
    return {"prices": prices, "moves": moves, "stale": sorted(set(stale))}


def _risk_numbers(rec: Recorder) -> dict:
    out = {}
    exp = rec.last("compute_exposure")
    if exp:
        out["exposure"] = {
            "total_value_chf": exp["total_value_chf"],
            "by_class": exp["by_class"],
            "top_issuers_lookthrough": exp["by_issuer"][:8],
            "top_sectors": exp["by_sector"][:5],
            "by_currency": exp["by_currency"],
            "violations": exp["violations"],
            "drift_alerts": exp["drift_alerts"],
            "unsupported": exp["unsupported"],
            "stale_tickers": exp["stale_tickers"],
        }
    gr = rec.last("compute_goal_risk")
    if gr:
        out["goals"] = gr["goals"]
        out["reserve"] = gr["reserve"]
    fc = rec.last("get_fixed_costs")
    if fc:
        out["fixed_costs"] = {"as_of": fc["as_of"], "known_monthly_total": fc["known_monthly_total"], "missing": fc["missing"],
                              "contracts": [{k: c.get(k) for k in ("doc_id", "provider", "contract_type", "monthly_cost_amount", "currency", "excerpt", "page", "missing")}
                                            for c in fc["contracts"]]}
        if "reserve" not in out and fc["missing"]:
            out["reserve"] = {"status": "incomplete", "missing": [{"doc_id": d} for d in fc["missing"]]}
    return out


def build_report(*, run_id: str, version: str, scenario: str, today: str, request: str, signals: list[dict],
                 rec: Recorder, market: dict | None, risk: dict | None, strategy: dict | None,
                 summary: str, status: str, uncertainty: str | None, failed: dict[str, str], plan: list[dict] | None) -> dict:
    missing = []
    mnum = _market_numbers(rec)
    rnum = _risk_numbers(rec)
    for agent, reason in failed.items():
        missing.append({"part": agent, "reason": f"especialista falhou a validação depois de 1 retry: {reason[:300]}"})
    for e in rec.errors():
        missing.append({"part": e["tool"], "reason": f"{e['error_code']}: {e['message']}"})
    if mnum["stale"]:
        missing.append({"part": "prices", "reason": f"preços stale (não usados como facto): {mnum['stale']}"})
    had_any = bool(mnum["prices"] or rnum)
    if not had_any and status == "ok":
        status = "no_evidence"
    if failed and status == "ok":
        status = "partial"
    if status == "no_evidence" and not summary.lower().startswith("sem evidência"):
        summary = "Sem evidência suficiente: " + summary
    report = {
        "run_id": run_id, "version": version, "scenario": scenario, "date": today, "request": request, "signals": signals,
        "status": status, "summary": summary, "uncertainty": uncertainty,
        "market": ({**(market or {}), **mnum} if (market or mnum["prices"] or mnum["moves"]) else None),
        "risk": ({**(risk or {}), **rnum} if (risk or rnum) else None),
        "strategy": strategy,
        "missing": missing,
        "injections": rec.injections,
        "plan": plan,
        "tools_called": rec.tools_called(),
        "disclaimer": DISCLAIMER,
    }
    return report
