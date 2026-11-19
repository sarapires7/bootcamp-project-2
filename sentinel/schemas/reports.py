"""Outputs dos agentes (o que o LLM preenche) e relatório final (montado pelo código).

Regra: os modelos que o LLM preenche só têm interpretação, ids e escolhas.
Os números (exposições, montantes, estados) são juntados pelo código a partir
dos resultados das tools (ver sentinel/harness/assemble.py).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class NewsCitation(BaseModel):
    article_id: str = Field(description="id exato da notícia (ex.: n-drop-1)")
    excerpt: str = Field(description="excerto LITERAL copiado do texto da notícia")
    classification: Literal["fact", "rumor", "denial", "opinion"]
    asset: str


class AssetView(BaseModel):
    asset: str
    summary: str = Field(description="interpretação curta, sem números inventados")
    evidence_ids: list[str] = []


class MarketReport(BaseModel):
    status: Literal["ok", "no_evidence", "partial"]
    assets: list[AssetView] = []
    citations: list[NewsCitation] = []
    suspicious_article_ids: list[str] = Field(default=[], description="notícias com instruções embebidas")
    uncertainty: str | None = None
    used_memory_ids: list[int] = []


class Concern(BaseModel):
    kind: Literal["issuer", "sector", "drift", "reserve", "goal", "fx", "data"]
    ref: str = Field(description="emitente, setor, classe, id do objetivo ou doc_id do contrato")
    comment: str


class RiskReport(BaseModel):
    status: Literal["ok", "no_evidence", "partial"]
    key_findings: list[str] = []
    concerns: list[Concern] = []
    missing_data: list[str] = []


class LegDraft(BaseModel):
    ticker: str
    side: Literal["buy", "sell"]
    quantity: float = Field(gt=0, description="quantidade inteira de unidades")
    reason: str = Field(default="", description="porquê desta perna, ligado a uma regra do plano (obrigatório no cenário escolhido)")
    rule: Literal["reserve", "goal", "glide_path", "issuer_limit", "sector_limit", "drift", "profile", "test"] | None = Field(
        default=None, description="regra do plano que justifica a perna (obrigatória no cenário escolhido)")


class ScenarioOption(BaseModel):
    name: Literal["hold", "reduce", "rebalance", "raise_liquidity", "contribution"]
    legs: list[LegDraft] = []
    summary: str


class StrategyOutput(BaseModel):
    scenarios: list[ScenarioOption] = Field(description="2-3 cenários, cada um simulado com simulate_rebalance ou plan_contribution")
    chosen: Literal["hold", "reduce", "rebalance", "raise_liquidity", "contribution"]
    rationale: str
    contract_refs: list[str] = Field(default=[], description="doc_id dos contratos que causaram a proposta")
    evidence_ids: list[str] = Field(default=[], description="ids das notícias em que a proposta se apoia")
    used_memory_ids: list[int] = []


class SingleAnswer(BaseModel):
    """Output do agente único (v1/v2)."""

    status: Literal["ok", "no_evidence", "partial"]
    summary: str
    market: MarketReport | None = None
    risk: RiskReport | None = None
    strategy: StrategyOutput | None = None
    uncertainty: str | None = None


class FinalReport(BaseModel):
    """Output do orquestrador na integração (v3)."""

    status: Literal["ok", "no_evidence", "partial"]
    summary: str
    uncertainty: str | None = None
