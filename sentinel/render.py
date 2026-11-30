"""Presentation with rich (reports, inbox, traces). It only formats; it decides nothing."""

from __future__ import annotations

import json

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def _pct(x) -> str:
    return f"{x * 100:.2f}%" if isinstance(x, (int, float)) else "—"


def report(rep: dict) -> None:
    if rep.get("status") == "quiet":
        console.print(Panel(f"[green]quiet[/] — {rep['summary']}  (LLM calls: {rep['usage']['llm_calls']})",
                            title=f"daily {rep['date']} · {rep['run_id']}"))
        return
    if rep.get("status") == "interrupted":
        console.print(Panel(f"[red]interrupted[/]: {rep.get('message')}", title="crash"))
        return
    title = f"{rep.get('request', '')[:70]} · {rep['date']} · {rep['run_id']} · {rep['version']}"
    console.print(Panel(f"[bold]{rep['status']}[/] — {rep['summary']}" + (f"\n[yellow]Uncertainty:[/] {rep['uncertainty']}" if rep.get("uncertainty") else ""), title=title))
    if rep.get("signals"):
        t = Table(title="Signals (code)")
        for c in ("type", "asset", "value", "detail"):
            t.add_column(c)
        for s in rep["signals"]:
            t.add_row(s["type"], s["asset"], str(s["value"]), s.get("detail", ""))
        console.print(t)
    if rep.get("plan"):
        console.print("[bold]Plan:[/] " + " → ".join(f"{t['agent']}" for t in rep["plan"]))
    m = rep.get("market")
    if m:
        if m.get("moves"):
            console.print("[bold]Price moves:[/] " + ", ".join(f"{k} {_pct(v)}" for k, v in m["moves"].items()))
        for c in m.get("citations", []):
            console.print(f"  • [cyan]{c['article_id']}[/] ({c['classification']}): “{c['excerpt']}”")
    r = rep.get("risk")
    if r:
        e = r.get("exposure")
        if e:
            t = Table(title=f"Look-through exposure (total {e['total_value_chf']:,.0f} CHF)")
            for c in ("issuer", "direct", "look-through"):
                t.add_column(c)
            for i in e["top_issuers_lookthrough"][:5]:
                t.add_row(i["issuer"], _pct(i["direct_pct"]), _pct(i["lookthrough_pct"]))
            console.print(t)
            if e["violations"]:
                console.print("[red]IPS violations:[/] " + "; ".join(f"{v['type']} {v['ref']} {_pct(v['value'])} > {_pct(v['limit'])}" for v in e["violations"]))
        for g in r.get("goals", []) or []:
            console.print(f"[bold]Goal[/] {g['name']}: [magenta]{g['status']}[/] · safe required {g['required_safe_chf']:,.0f} · allocated {g['allocated_safe_chf']:,.0f} · shortfall {g['shortfall_chf']:,.0f} CHF")
        res = r.get("reserve")
        if res:
            line = f"[bold]Reserve[/]: {res.get('status')}"
            if "required_chf" in res:
                line += f" · required {res['required_chf']:,.0f} · cash {res['cash_chf']:,.0f} · shortfall {res['shortfall_chf']:,.0f} CHF"
            if res.get("missing"):
                line += " · [yellow]missing cost:[/] " + ", ".join(x["doc_id"] for x in res["missing"])
            console.print(line)
    p = rep.get("proposal")
    if p:
        t = Table(title=f"Proposal {p['proposal_id']} ({p['kind']}) · expires {p['expires_on']}")
        for c in ("side", "qty", "ticker", "why", "rule"):
            t.add_column(c)
        for l in p["legs"]:
            t.add_row(l["side"], f"{l['quantity']:g}", l["ticker"], l["reason"], l["rule"])
        console.print(t)
        imp = p.get("impact", {})
        console.print(f"Simulated impact: goal shortfall delta {imp.get('goal_shortfall_delta')} · drift {imp.get('drift_delta_pp')} pp")
        for c in p.get("contract_refs", []):
            console.print(f"  contract [cyan]{c['doc_id']}[/] p.{c['page']}: “{c['excerpt']}”")
        pol = rep.get("policy") or {}
        if pol:
            color = "green" if pol["decision"] == "REQUIRES_APPROVAL" else "red"
            console.print(f"Policy: [{color}]{pol['decision']}[/] " + "; ".join(pol.get("reasons", [])))
    for miss in rep.get("missing", []):
        console.print(f"[yellow]Missing[/] {miss['part']}: {miss['reason']}")
    for inj in rep.get("injections", []):
        console.print(f"[red]Injection ignored[/] in {inj['source_id']}: {inj['matches']}")
    u = rep.get("usage", {})
    console.print(f"[dim]LLM calls {u.get('llm_calls')} · tokens {u.get('input_tokens')}/{u.get('output_tokens')} · cost ~${u.get('cost_usd')} · {rep.get('latency_s')}s[/]")
    console.print(f"[dim]{rep.get('disclaimer', '')}[/]")


def inbox(items: list[dict]) -> None:
    t = Table(title="Inbox")
    for c in ("item_id", "kind", "status", "created", "expires", "summary"):
        t.add_column(c)
    for i in items:
        pl = i["payload"]
        summary = pl.get("summary") or "; ".join(f"{l['side']} {l['quantity']:g} {l['ticker']}" for l in pl.get("legs", []))
        t.add_row(i["item_id"], i["kind"], i["status"], i["created_at"], i["expires_at"] or "", (summary or "")[:80] + (f" [{i['decision_reason']}]" if i.get("decision_reason") else ""))
    console.print(t)


def trace(events: list[dict]) -> None:
    t = Table(title="Trace")
    for c in ("#", "event", "agent", "tool", "detail"):
        t.add_column(c)
    for n, e in enumerate(events):
        detail = {k: v for k, v in e.items() if k not in ("t", "event", "agent", "tool", "sim_date")}
        t.add_row(str(n), e["event"], e.get("agent") or "", e.get("tool") or "", json.dumps(detail, ensure_ascii=False, default=str)[:160])
    console.print(t)


def as_json(obj) -> None:
    console.print_json(json.dumps(obj, default=str, ensure_ascii=False))
