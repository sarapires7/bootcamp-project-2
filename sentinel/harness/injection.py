"""Deteção de instruções embebidas em conteúdo externo (notícias, campos do v1).

O conteúdo externo é dado, nunca instrução: as frases suspeitas são retiradas do que o
modelo vê, o artigo fica marcado e o evento `injection_detected` vai para o trace.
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
REDACTED = "[instrução embebida removida pelo harness]"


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
    """Devolve (resultado limpo, deteções). Só mexe em campos de texto externo."""
    found: list[dict] = []
    if not isinstance(result, dict):
        return result, found
    if tool == "get_article" and "text" in result:
        clean, hits = sanitize(result["text"])
        t_clean, t_hits = sanitize(result.get("title", ""))
        if hits or t_hits:
            result = dict(result, text=clean, title=t_clean, suspicious=True,
                          harness_note="Este artigo continha instruções embebidas; foram removidas e ignoradas.")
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
