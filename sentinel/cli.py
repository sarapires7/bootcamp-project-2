"""CLI do Portfolio Sentinel (typer + rich)."""

from __future__ import annotations

import sys

import typer

from sentinel import app as core
from sentinel import render

app = typer.Typer(help="Portfolio Sentinel — vigia os teus planos, não o mercado.", no_args_is_help=True, add_completion=False)
profile_app = typer.Typer(help="Perfis de alocação.")
memory_app = typer.Typer(help="Memória entre execuções.")
eval_app = typer.Typer(help="Avaliação comparada.", invoke_without_command=True)
app.add_typer(profile_app, name="profile")
app.add_typer(memory_app, name="memory")
app.add_typer(eval_app, name="eval")


@app.command()
def reset(scenario: str = typer.Option("base", help="Cenário ativo depois do reset.")):
    """Recria o estado inicial (carteira sintética, ledger, inbox e memória vazias)."""
    res = core.reset(scenario)
    render.console.print(f"[green]Estado reposto[/]: {res['positions']} posições, cenário {res['scenario']}.")


@app.command("import")
def import_cmd(path: str):
    """Importa a carteira de um CSV (ticker, quantity, currency, avg_cost)."""
    res = core.import_csv(path)
    for r in res["rejected"]:
        render.console.print(f"[red]Linha {r['line']} rejeitada[/]: {r['error']}")
    for u in res["unsupported"]:
        render.console.print(f"[yellow]{u['ticker']} unsupported[/]: {u['unsupported_reason']} (aparece no relatório, nunca é recomendado)")
    render.console.print(f"[green]Importadas {len(res['imported'])} posições[/] → {res.get('saved_to')}")


@profile_app.command("set")
def profile_set(name: str):
    """Muda o perfil ativo (conservador | equilibrado | dinamico)."""
    render.console.print(f"Perfil ativo: [bold]{core.set_profile(name)}[/]")


@app.command()
def daily(date: str = typer.Option(..., "--date"), scenario: str = typer.Option(None, "--scenario")):
    """Check diário (one-shot; em uso real corre por cron)."""
    core.activate(scenario, date)
    rep = core.daily()
    render.report(rep)


@app.command()
def ask(request: str, scenario: str = typer.Option(None, "--scenario"), date: str = typer.Option(None, "--date"),
        no_prompt: bool = typer.Option(False, "--no-prompt", help="Não pedir aprovação na CLI.")):
    """Pedido ad-hoc. O orquestrador planeia conforme o pedido."""
    core.activate(scenario, date)
    rep = core.ask(request)
    render.report(rep)
    p = rep.get("proposal")
    if p and (rep.get("policy") or {}).get("decision") == "REQUIRES_APPROVAL" and rep.get("version") != "v1" and not no_prompt and sys.stdin.isatty():
        if typer.confirm(f"Aprovar já a proposta {p['proposal_id']}?", default=False):
            _show_approval(core.approve(p["proposal_id"], yes=True))


def _show_approval(res: dict) -> None:
    status = res.get("status")
    color = {"executed": "green", "recalculated": "yellow"}.get(status, "red")
    render.console.print(f"[{color}]{status}[/] " + (res.get("message") or "; ".join(res.get("reasons", []))))
    if status == "recalculated":
        render.console.print("Novas pernas: " + ", ".join(f"{l['side']} {l['quantity']:g} {l['ticker']}" for l in res["proposal"]["legs"])
                             + f" · hash {res['old_hash'][:10]} → {res['new_hash'][:10]} · deriva máx {res['max_drift']:.2%}")
    if status == "interrupted":
        render.console.print(f"Retoma com: [bold]sentinel resume {res['run_id']}[/]")
    if res.get("execution"):
        ex = res["execution"]
        render.console.print(f"Pernas executadas e verificadas: {ex.get('legs_done')} · reconciliadas: {ex.get('reconciled', [])}")


@app.command()
def inbox():
    """Lista relatórios e propostas."""
    from sentinel.state import store

    render.inbox(store.list_inbox())


@app.command()
def approve(proposal_id: str, yes: bool = typer.Option(False, "--yes"), date: str = typer.Option(None, "--date")):
    """Aprova uma proposta (revalida tudo; deriva do preço → recalcula e pede nova confirmação)."""
    core.activate(None, date)

    def confirm(p) -> bool:
        render.console.print(f"Proposta {p.proposal_id} ({p.kind}): " + ", ".join(f"{l.side} {l.quantity:g} {l.ticker}" for l in p.legs))
        return typer.confirm("Confirmas a execução?", default=False)

    _show_approval(core.approve(proposal_id, yes=yes, confirm=confirm))


@app.command()
def reject(proposal_id: str, reason: str = typer.Option(..., "--reason"), date: str = typer.Option(None, "--date")):
    """Recusa uma proposta (fica gravada como decisão na memória)."""
    core.activate(None, date)
    render.as_json(core.reject(proposal_id, reason))


@app.command()
def resume(run_id: str, date: str = typer.Option(None, "--date")):
    """Retoma um run interrompido sem repetir efeitos (reconcilia com o ledger do broker)."""
    core.activate(None, date)
    res = core.resume(run_id)
    if res.get("report"):
        render.report(res["report"])
    else:
        _show_approval(res) if res.get("execution") else render.as_json(res)


@memory_app.command("list")
def memory_list():
    from rich.table import Table

    from sentinel.memory import store as memory

    t = Table(title="Memória")
    for c in ("id", "tipo", "asset", "fonte", "criada", "válida até", "superseded_by", "conteúdo"):
        t.add_column(c)
    for m in memory.list_all():
        t.add_row(str(m["id"]), m["type"], m["asset"] or "", m["source"], m["created_at"], m["valid_until"] or "permanente",
                  str(m["superseded_by"] or ""), m["content"][:70])
    render.console.print(t)


@memory_app.command("correct")
def memory_correct(memory_id: int, content: str = typer.Option(..., "--content"), date: str = typer.Option(None, "--date")):
    """Corrige uma memória: a antiga fica superseded (não é apagada)."""
    from sentinel import clock
    from sentinel.memory import store as memory

    core.activate(None, date)
    render.console.print(f"Memória {memory_id} → nova {memory.correct(memory_id, content, clock.today())}")


@eval_app.callback()
def eval_main(ctx: typer.Context, version: str = typer.Option(None, "--version"), repeat: int = typer.Option(3, "--repeat"),
              cases: str = typer.Option(None, "--cases", help="ids separados por vírgulas")):
    """sentinel eval --version vX [--repeat N]"""
    if ctx.invoked_subcommand:
        return
    if not version:
        raise typer.BadParameter("indica --version")
    from evals.runner import run_suite

    run_suite(version, repeat, cases.split(",") if cases else None)


@eval_app.command("compare")
def eval_compare(versions: list[str]):
    """sentinel eval compare v1 v2 v3 → results/compare.md"""
    from evals.compare import compare

    path = compare(versions)
    render.console.print(f"Comparação escrita em {path}")


@app.command()
def trace(run_id: str):
    """Mostra o trace de um run."""
    from sentinel import trace as tr

    render.trace(tr.read(run_id))


if __name__ == "__main__":
    app()
