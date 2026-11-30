"""Central configuration: paths, model, version and per-token prices.

Secrets come only from `.env` (loaded here with no extra dependencies).
"""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SCENARIOS_DIR = DATA_DIR / "scenarios"
TRACES_DIR = ROOT / "traces"
RESULTS_DIR = ROOT / "results"
PROMPTS_DIR = ROOT / "sentinel" / "agents" / "prompts"


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")
os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")


def state_dir() -> Path:
    path = Path(os.environ.get("SENTINEL_STATE_DIR", ROOT / "state"))
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_name() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")


VERSIONS = ("v1", "v2", "v3")


def version() -> str:
    v = os.environ.get("SENTINEL_VERSION", "v3")
    if v not in VERSIONS:
        raise ValueError(f"Invalid SENTINEL_VERSION: {v}")
    return v


def features(v: str | None = None) -> dict[str, bool]:
    v = v or version()
    level = VERSIONS.index(v)
    return {"memory": level >= 1, "policy": level >= 1, "execution": level >= 1, "daily": level >= 1, "multiagent": level >= 2}


# USD per 1M tokens (input, output). An estimate; adjust it if the price changes.
PRICING = {
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60),
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    pin, pout = PRICING.get(model, PRICING["gpt-4.1-mini"])
    return round(input_tokens / 1e6 * pin + output_tokens / 1e6 * pout, 6)
