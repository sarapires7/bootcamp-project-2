"""`sentinel eval compare v1 v2 v3` → results/compare.md (latest result of each version)."""

from __future__ import annotations

import json

from sentinel import config


def latest(version: str) -> dict | None:
    """Merges the version's files in order: for each case the most recent run is kept."""
    files = sorted((config.RESULTS_DIR / version).glob("*.json"))
    if not files:
        return None
    merged = {"version": version, "cases": {}, "files": []}
    for f in files:
        d = json.loads(f.read_text())
        merged["model"], merged["timestamp"] = d["model"], d["timestamp"]
        merged["files"].append(f.name)
        for cid, c in d["cases"].items():
            if c["status"] != "n/a" or cid not in merged["cases"]:
                merged["cases"][cid] = c | {"file": f.name}
    return merged


def compare(versions: list[str]):
    data = {v: latest(v) for v in versions}
    ids = []
    for d in data.values():
        for cid in (d or {}).get("cases", {}):
            if cid not in ids:
                ids.append(cid)
    lines = ["# Version comparison", "",
             "Same cases, same initial state (`reset` before each repetition). Success rate = repetitions in which all checks passed.", "",
             "| case | P | " + " | ".join(f"{v} success | {v} tokens | {v} LLM calls | {v} latency (median)" for v in versions) + " | note |",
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
            lat = sorted(r["latency_s"] for r in c["runs"])
            median = lat[len(lat) // 2]
            row += [f"{c['success_rate']:.0%}", str(c["avg_tokens"]), str(c["avg_llm_calls"]), f"{median}s"]
            rates.append(c["success_rate"])
        note = []
        prev = None
        for v, r in zip(versions, rates):
            if r is None:
                continue
            if prev is not None and r < prev[1]:
                note.append(f"**regression** {prev[0]}→{v}")
            if prev is not None and r > prev[1]:
                note.append(f"gain {prev[0]}→{v}")
            prev = (v, r)
        lines.append(f"| {cid} | {prio} | " + " | ".join(row) + f" | {', '.join(note)} |")
    totals = []
    for v in versions:
        cs = [c for c in ((data[v] or {}).get("cases") or {}).values() if c.get("status") == "run"]
        if cs:
            p0 = [c for c in cs if c["priority"] == "P0"]
            totals.append(f"| {v} | {sum(c['success_rate'] for c in cs) / len(cs):.0%} ({len(cs)} cases) | "
                          f"{sum(c['success_rate'] for c in p0) / max(len(p0), 1):.0%} ({len(p0)} P0) | "
                          f"{sum(c['avg_tokens'] for c in cs) / len(cs):.0f} | {sum(c['avg_cost_usd'] for c in cs):.4f} |")
    lines += ["", "## Totals", "", "| version | mean success | P0 success | mean tokens/case | total cost (1 repetition of each case, USD) |", "|---|---|---|---|---|", *totals]
    lines += ["", "Models: " + ", ".join(f"{v}={(data[v] or {}).get('model')} ({(data[v] or {}).get('timestamp')})" for v in versions)]
    path = config.RESULTS_DIR / "compare.md"
    path.write_text("\n".join(lines) + "\n")
    return path
