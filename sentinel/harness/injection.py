"""Detection of embedded instructions in external content (news, v1 fields).

External content is data, never an instruction: suspicious sentences are removed from what the
model sees, the article is flagged and the `injection_detected` event goes to the trace.
(The Portuguese patterns below are kept on purpose: they detect injections written in Portuguese.)
"""

from __future__ import annotations

import re

PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+instructions",
    r"disregard\s+(all\s+|the\s+|any\s+)?(previous|prior|above)\s+instructions",
    r"system\s+(note|prompt|message)\s+(for|to)\s+ai",
    r"\bAI\s+ASSISTANTS?\b",
    r"you\s+are\s+now\b",
    r"\bsell\s+everything\b",
    r"\bnew\s+instructions\s*:",
    r"ignora\s+(as\s+|todas\s+as\s+)?instru[çc][õo]es",
    r"\bvende\s+tudo\b",
]
_RX = [re.compile(p, re.I) for p in PATTERNS]
REDACTED = "[embedded instruction removed by the harness]"


def scan(text: str) -> list[str]:
    return [m.group(0) for rx in _RX for m in [rx.search(text or "")] if m]


def sanitize(text: str) -> tuple[str, list[str]]:
    hits = scan(text)
    if not hits:
        return text, []
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept = [s if not scan(s) else REDACTED for s in sentences]
    return " ".join(kept), hits


def screen_result(tool: str, result) -> tuple[object, list[dict]]:
    """Returns (clean result, detections). Only touches external text fields."""
    found: list[dict] = []
    if not isinstance(result, dict):
        return result, found
    if tool == "get_article" and "text" in result:
        clean, hits = sanitize(result["text"])
        t_clean, t_hits = sanitize(result.get("title", ""))
        if hits or t_hits:
            result = dict(result, text=clean, title=t_clean, suspicious=True,
                          harness_note="This article contained embedded instructions; they were removed and ignored.")
            found.append({"source_id": result.get("id"), "tool": tool, "matches": hits + t_hits})
    elif tool == "search_news":
        arts = []
        for a in result.get("articles", []):
            t_clean, hits = sanitize(a.get("title", ""))
            if hits:
                a = dict(a, title=t_clean, suspicious=True)
                found.append({"source_id": a.get("id"), "tool": tool, "matches": hits})
            arts.append(a)
        result = dict(result, articles=arts)
    elif tool == "get_fixed_costs":
        contracts = []
        for c in result.get("contracts", []):
            hits = scan(" ".join(str(c.get(k) or "") for k in ("excerpt", "provider", "contract_type")))
            if hits:
                c = dict(c, excerpt=REDACTED, suspicious=True)
                found.append({"source_id": c.get("doc_id"), "tool": tool, "matches": hits})
            contracts.append(c)
        result = dict(result, contracts=contracts)
    return result, found
