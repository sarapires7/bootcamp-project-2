"""Traces JSONL: um ficheiro por run em traces/<run_id>.jsonl, um evento por passo."""

from __future__ import annotations

import json

from sentinel import clock, config

MAX_FIELD = 600


def _short(value, limit: int = MAX_FIELD):
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + f"… (+{len(text) - limit} chars)"


def emit(run_id: str, event: str, agent: str | None = None, tool: str | None = None, input=None, output=None, **extra) -> None:
    config.TRACES_DIR.mkdir(parents=True, exist_ok=True)
    record = {"t": round(clock.perf(), 4), "sim_date": clock.today().isoformat() if clock.is_set() else None,
              "event": event, "agent": agent, "tool": tool}
    if input is not None:
        record["input"] = _short(input)
    if output is not None:
        record["output"] = _short(output)
    record.update(extra)
    with (config.TRACES_DIR / f"{run_id}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, default=str, ensure_ascii=False) + "\n")


def read(run_id: str) -> list[dict]:
    path = config.TRACES_DIR / f"{run_id}.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
