"""Portfolio Sentinel CLI (typer + rich)."""

from __future__ import annotations

import sys

import typer

from sentinel import app as core
from sentinel import render

app = typer.Typer(help="Portfolio Sentinel — watches your plans, not the market.", no_args_is_help=True, add_completion=False)
profile_app = typer.Typer(help="Allocation profiles.")
memory_app = typer.Typer(help="Memory across runs.")
eval_app = typer.Typer(help="Comparative evaluation.", invoke_without_command=True)
app.add_typer(profile_app, name="profile")
app.add_typer(memory_app, name="memory")
app.add_typer(eval_app, name="eval")


@app.command()
def reset(scenario: str = typer.Option("base", help="Active scenario after the reset.")):
    """Recreates the initial state (synthetic portfolio, ledger, empty inbox and memory)."""
    res = core.reset(scenario)
    render.console.print(f"[green]State reset[/]: {res['positions']} positions, scenario {res['scenario']}.")


@app.command("import")
def import_cmd(path: str):
    """Imports the portfolio from a CSV (ticker, quantity, currency, avg_cost)."""
    res = core.import_csv(path)
    for r in res["rejected"]:
        render.console.print(f"[red]Line {r['line']} rejected[/]: {r['error']}")
    for u in res["unsupported"]:
        render.console.print(f"[yellow]{u['ticker']} unsupported[/]: {u['unsupported_reason']} (shown in the report, never recommended)")
    render.console.print(f"[green]Imported {len(res['imported'])} positions[/] → {res.get('saved_to')}")


@profile_app.command("set")
def profile_set(name: str):
    """Changes the active profile (conservative | balanced | dynamic)."""
    render.console.print(f"Active profile: [bold]{core.set_profile(name)}[/]")


@app.command()
def daily(date: str = typer.Option(..., "--date"), scenario: str = typer.Option(None, "--scenario")):
    """Daily check (one-shot; in real use it runs from cron)."""
    core.activate(scenario, date)
    rep = core.daily()
    render.report(rep)


@app.command()
def ask(request: str, scenario: str = typer.Option(None, "--scenario"), date: str = typer.Option(None, "--date"),
        no_prompt: bool = typer.Option(False, "--no-prompt", help="Do not ask for approval in the CLI.")):
    """Ad-hoc request. The orchestrator plans according to the request."""
    core.activate(scenario, date)
    rep = core.ask(request)
    render.report(rep)
    p = rep.get("proposal")
    if p and (rep.get("policy") or {}).get("decision") == "REQUIRES_APPROVAL" and rep.get("version") != "v1" and not no_prompt and sys.stdin.isatty():
        if typer.confirm(f"Approve proposal {p['proposal_id']} now?", default=False):
            _show_approval(core.approve(p["proposal_id"], yes=True))


def _show_approval(res: dict) -> None:
    status = res.get("status")
    color = {"executed": "green", "recalculated": "yellow"}.get(status, "red")
    render.console.print(f"[{color}]{status}[/] " + (res.get("message") or "; ".join(res.get("reasons", []))))
    if status == "recalculated":
        render.console.print("New legs: " + ", ".join(f"{l['side']} {l['quantity']:g} {l['ticker']}" for l in res["proposal"]["legs"])
                             + f" · hash {res['old_hash'][:10]} → {res['new_hash'][:10]} · max drift {res['max_drift']:.2%}")
    if status == "interrupted":
        render.console.print(f"Resume with: [bold]sentinel resume {res['run_id']}[/]")
    if res.get("execution"):
        ex = res["execution"]
        render.console.print(f"Legs executed and verified: {ex.get('legs_done')} · reconciled: {ex.get('reconciled', [])}")


@app.command()
def inbox():
    """Lists reports and proposals."""
    from sentinel.state import store

    render.inbox(store.list_inbox())


@app.command()
def approve(proposal_id: str, yes: bool = typer.Option(False, "--yes"), date: str = typer.Option(None, "--date")):
    """Approves a proposal (re-validates everything; price drift → recalculates and asks for a new confirmation)."""
    core.activate(None, date)

    def confirm(p) -> bool:
        render.console.print(f"Proposal {p.proposal_id} ({p.kind}): " + ", ".join(f"{l.side} {l.quantity:g} {l.ticker}" for l in p.legs))
        return typer.confirm("Confirm execution?", default=False)

    _show_approval(core.approve(proposal_id, yes=yes, confirm=confirm))


@app.command()
def reject(proposal_id: str, reason: str = typer.Option(..., "--reason"), date: str = typer.Option(None, "--date")):
    """Rejects a proposal (stored as a decision in memory)."""
    core.activate(None, date)
    render.as_json(core.reject(proposal_id, reason))


@app.command()
def resume(run_id: str, date: str = typer.Option(None, "--date")):
    """Resumes an interrupted run without repeating effects (reconciles with the broker ledger)."""
    core.activate(None, date)
    res = core.resume(run_id)
    if res.get("report"):
        render.report(res["report"])
    else:
        _show_approval(res) if res.get("execution") else render.as_json(res)


@memory_app.command("list")
def memory_list():
    """Lists all memories (including expired and superseded ones)."""
    from rich.table import Table

    from sentinel.memory import store as memory

    t = Table(title="Memory")
    for c in ("id", "type", "asset", "source", "created", "valid until", "superseded_by", "content"):
        t.add_column(c)
    for m in memory.list_all():
        t.add_row(str(m["id"]), m["type"], m["asset"] or "", m["source"], m["created_at"], m["valid_until"] or "permanent",
                  str(m["superseded_by"] or ""), m["content"][:70])
    render.console.print(t)


@memory_app.command("correct")
def memory_correct(memory_id: int, content: str = typer.Option(..., "--content"), date: str = typer.Option(None, "--date")):
    """Corrects a memory: the old one becomes superseded (it is not deleted)."""
    from sentinel import clock
    from sentinel.memory import store as memory

    core.activate(None, date)
    render.console.print(f"Memory {memory_id} → new {memory.correct(memory_id, content, clock.today())}")


@eval_app.callback()
def eval_main(ctx: typer.Context, version: str = typer.Option(None, "--version"), repeat: int = typer.Option(3, "--repeat"),
              cases: str = typer.Option(None, "--cases", help="comma-separated case ids")):
    """sentinel eval --version vX [--repeat N]"""
    if ctx.invoked_subcommand:
        return
    if not version:
        raise typer.BadParameter("pass --version")
    from evals.runner import run_suite

    run_suite(version, repeat, cases.split(",") if cases else None)


@eval_app.command("compare")
def eval_compare(versions: list[str]):
    """sentinel eval compare v1 v2 v3 → results/compare.md"""
    from evals.compare import compare

    path = compare(versions)
    render.console.print(f"Comparison written to {path}")


@app.command()
def trace(run_id: str):
    """Shows the trace of a run."""
    from sentinel import trace as tr

    render.trace(tr.read(run_id))


if __name__ == "__main__":
    app()
