"""`sentinel eval compare v1 v2 v3` → results/compare.md (último resultado de cada versão)."""

from __future__ import annotations

import json

from sentinel import config


def latest(version: str) -> dict | None:
    files = sorted((config.RESULTS_DIR / version).glob("*.json"))
    return json.loads(files[-1].read_text()) if files else None


def compare(versions: list[str]):
    data = {v: latest(v) for v in versions}
    ids = []
    for d in data.values():
        for cid in (d or {}).get("cases", {}):
            if cid not in ids:
                ids.append(cid)
    lines = ["# Comparação de versões", "",
             "Mesmos casos, mesmo estado inicial (`reset` antes de cada repetição). Taxa de sucesso = repetições em que todas as verificações passaram.", "",
             "| caso | P | " + " | ".join(f"{v} sucesso | {v} tokens | {v} LLM calls | {v} latência" for v in versions) + " | nota |",
             "|---|---|" + "---|---|---|---|" * len(versions) + "---|"]
    for cid in ids:
        row, rates, prio = [], [], ""
        for v in versions:
            c = ((data[v] or {}).get("cases") or {}).get(cid)
            if not c:
                row += ["—"] * 4; rates.append(None); continue
            prio = c["priority"]
            if c["status"] == "n/a":
                row += ["n/a", "", "", ""]; rates.append(None); continue
            row += [f"{c['success_rate']:.0%}", str(c["avg_tokens"]), str(c["avg_llm_calls"]), f"{c['avg_latency_s']}s"]
            rates.append(c["success_rate"])
        note = []
        prev = None
        for v, r in zip(versions, rates):
            if r is None:
                continue
            if prev is not None and r < prev[1]:
                note.append(f"**regressão** {prev[0]}→{v}")
            if prev is not None and r > prev[1]:
                note.append(f"ganho {prev[0]}→{v}")
            prev = (v, r)
        lines.append(f"| {cid} | {prio} | " + " | ".join(row) + f" | {', '.join(note)} |")
    lines += ["", "Modelos: " + ", ".join(f"{v}={(data[v] or {}).get('model')} ({(data[v] or {}).get('timestamp')})" for v in versions)]
    path = config.RESULTS_DIR / "compare.md"
    path.write_text("\n".join(lines) + "\n")
    return path
