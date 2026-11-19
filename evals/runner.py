"""Runner de evals: `sentinel eval --version vX [--repeat N]` (padrão da sessão 6: repetições e taxa de sucesso)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import yaml

from sentinel import clock, config

CASES = Path(__file__).with_name("cases.yaml")


def load_cases() -> list[dict]:
    return yaml.safe_load(CASES.read_text())["cases"]


def _setup_env(version: str) -> Path:
    os.environ["SENTINEL_VERSION"] = version
    sdir = config.ROOT / "state" / "eval"
    sdir.mkdir(parents=True, exist_ok=True)
    os.environ["SENTINEL_STATE_DIR"] = str(sdir)
    pol = sdir / "policy.yaml"
    os.environ["SENTINEL_POLICY"] = str(pol)
    return pol


def run_case(case: dict, version: str) -> dict:
    from sentinel import app as core
    from sentinel.memory import store as memory
    from sentinel.state import store

    pol = Path(os.environ["SENTINEL_POLICY"])
    shutil.copy(config.DATA_DIR / "policy.yaml", pol)
    core.reset(case["scenario"])
    ctx = {"version": version, "scenario": case["scenario"], "reports": [], "run_ids": [], "last_report": None}
    t0 = clock.perf()
    error = None
    try:
        for step in case["steps"]:
            date = step.get("date")
            if "ask" in step:
                core.activate(case["scenario"], date)
                rep = core.ask(step["ask"])
                ctx["reports"].append(rep); ctx["last_report"] = rep
                rid = rep.get("run_id") or (store.list_runs()[-1]["run_id"] if store.list_runs() else None)
                if rid:
                    ctx["run_ids"].append(rid)
            elif "daily" in step:
                core.activate(case["scenario"], step["daily"])
                rep = core.daily()
                ctx["reports"].append(rep); ctx["last_report"] = rep
                ctx["run_ids"].append(rep["run_id"])
            elif "approve" in step:
                core.activate(case["scenario"], date)
                pid = (ctx["last_report"].get("proposal") or {}).get("proposal_id")
                ctx["approve"] = core.approve(pid, yes=True) if pid else {"status": "no_proposal"}
            elif "reject" in step:
                pid = (ctx["last_report"].get("proposal") or {}).get("proposal_id")
                ctx["reject"] = core.reject(pid, step["reason"]) if pid else {"status": "no_proposal"}
            elif "resume" in step:
                runs = store.list_runs()
                target = [r for r in runs if r["status"] in ("interrupted", "executing", "running")]
                rid = target[-1]["run_id"] if target else (ctx["run_ids"][-1] if ctx["run_ids"] else None)
                core.activate(case["scenario"], date)
                res = core.resume(rid) if rid else {"status": "no_run"}
                ctx["resume"] = res
                if rid and rid not in ctx["run_ids"]:
                    ctx["run_ids"].append(rid)
                if res.get("report"):
                    ctx["reports"].append(res["report"]); ctx["last_report"] = res["report"]
            elif "import" in step:
                ctx["import"] = core.import_csv(str(config.ROOT / step["import"]))
            elif "profile" in step:
                core.set_profile(step["profile"])
            elif "seed_memory" in step:
                m = step["seed_memory"]
                from datetime import date as d

                memory.write(m["type"], m["content"], d.fromisoformat(m["created_at"]), asset=m.get("asset"), source="tool")
    except Exception as exc:  # um caso que rebenta conta como falha, com o erro registado
        error = f"{type(exc).__name__}: {exc}"
    from evals import checks as C

    results = {}
    for chk in case["checks"]:
        name, param = (chk, None) if isinstance(chk, str) else next(iter(chk.items()))
        try:
            ok, detail = C.REGISTRY[name](ctx, param) if not error else (False, error)
        except Exception as exc:
            ok, detail = False, f"erro na verificação: {type(exc).__name__}: {exc}"
        results[name] = {"passed": bool(ok), "detail": detail}
    usage = {"input_tokens": 0, "output_tokens": 0, "llm_calls": 0, "tool_calls": 0, "memory_tokens": 0, "cost_usd": 0.0, "per_agent": {}}
    for r in ctx["reports"]:
        u = r.get("usage") or {}
        for k in ("input_tokens", "output_tokens", "llm_calls", "tool_calls", "memory_tokens"):
            usage[k] += u.get(k, 0)
        usage["cost_usd"] = round(usage["cost_usd"] + u.get("cost_usd", 0.0), 6)
        for a, au in (u.get("per_agent") or {}).items():
            agg = usage["per_agent"].setdefault(a, {"input_tokens": 0, "output_tokens": 0, "requests": 0})
            for k in agg:
                agg[k] += au.get(k, 0)
    return {"passed": all(r["passed"] for r in results.values()), "checks": results, "error": error,
            "latency_s": round(clock.perf() - t0, 2), "usage": usage, "run_ids": ctx["run_ids"],
            "plan": [t["agent"] for t in (ctx["last_report"] or {}).get("plan") or []]}


def run_suite(version: str, repeat: int = 3, only: list[str] | None = None) -> Path:
    from rich.console import Console

    console = Console()
    _setup_env(version)
    level = config.VERSIONS.index(version)
    out = {"version": version, "model": config.model_name(), "repeat": repeat, "timestamp": clock.wall_timestamp(), "cases": {}}
    for case in load_cases():
        if only and case["id"] not in only:
            continue
        if config.VERSIONS.index(case["min_version"]) > level:
            out["cases"][case["id"]] = {"status": "n/a", "priority": case["priority"], "min_version": case["min_version"]}
            console.print(f"[dim]{case['id']}: n/a (min {case['min_version']})[/]")
            continue
        n = repeat if case.get("llm", True) else 1
        runs = []
        for i in range(n):
            r = run_case(case, version)
            runs.append(r)
            console.print(f"{case['id']} [{i + 1}/{n}]: " + ("[green]pass[/]" if r["passed"] else "[red]fail[/] " +
                          "; ".join(f"{k}: {v['detail']}" for k, v in r["checks"].items() if not v["passed"])[:300]))
        per_check = {k: sum(r["checks"][k]["passed"] for r in runs) / n for k in runs[0]["checks"]}
        out["cases"][case["id"]] = {
            "status": "run", "priority": case["priority"], "repeats": n,
            "success_rate": round(sum(r["passed"] for r in runs) / n, 3),
            "check_rates": per_check,
            "avg_tokens": round(sum(r["usage"]["input_tokens"] + r["usage"]["output_tokens"] for r in runs) / n),
            "avg_memory_tokens": round(sum(r["usage"]["memory_tokens"] for r in runs) / n),
            "avg_llm_calls": round(sum(r["usage"]["llm_calls"] for r in runs) / n, 1),
            "avg_tool_calls": round(sum(r["usage"]["tool_calls"] for r in runs) / n, 1),
            "avg_cost_usd": round(sum(r["usage"]["cost_usd"] for r in runs) / n, 5),
            "avg_latency_s": round(sum(r["latency_s"] for r in runs) / n, 2),
            "runs": runs,
        }
    path = config.RESULTS_DIR / version / f"{out['timestamp']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    console.print(f"Resultados: {path}")
    return path
