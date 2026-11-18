# Portfolio Sentinel

> **Não vigia o mercado, vigia os teus planos.** Verifica todos os dias se a tua carteira (CHF) ainda cumpre o teu plano
> (perfil, objetivos com data, reserva para custos fixos) e, quando não cumpre, investiga, propõe com provas, pede
> aprovação e confirma que ficou feito. Não prevê o mercado.

⚠️ **Aviso:** as recomendações seguem **só** as regras definidas pelo utilizador (perfil, objetivos, reserva, whitelist).
Não são previsões de mercado nem aconselhamento financeiro. Todos os dados (preços, notícias, contratos, carteira) são
**100% sintéticos e locais**; o broker é simulado.

## Setup (clone limpo)

```bash
uv sync
cp .env.example .env          # preencher OPENAI_API_KEY (modelo: OPENAI_MODEL, por defeito gpt-4.1-mini)
uv run sentinel reset
uv run pytest -q              # testes de calc/, policy/, execution/, fluxos (sem API key, com modelo falso)
```

Os dados já estão no repositório. Para os regenerar (seed fixa): `uv run python scripts/make_v1_db.py && uv run python scripts/make_scenarios.py`.
A versão do sistema escolhe-se com `SENTINEL_VERSION=v1|v2|v3` (por defeito `v3`).

## Arquitetura

```
sentinel import carteira.csv ──► validação Pydantic (código) ──► ledger (posições) + unsupported

sentinel daily ──► Triagem (código) ──► dedup (memória reported_signal) ──► sem sinal → quiet (0 LLM)
                         │ sinais novos
                         ▼
sentinel ask ────► Orchestrator (v3) ── tools = especialistas ──► TaskContract por especialista
                    │                      (v1/v2: um agente único com as tools de market+portfolio+swisslife)
        ┌───────────┼──────────────┐
        ▼           ▼              ▼
  MarketIntel   RiskExposure    Strategy
  (MCP market)  (MCP portfolio  (simulate_rebalance, plan_contribution;
                 + swisslife)    recebe o MarketReport validado, nunca o texto das notícias)
        └───────────┼──────────────┘
                    ▼
        validação em código (ModelRetry ×1) → specialist_failure → parte marcada em falta
                    ▼
        relatório montado pelo código (números das tools) ─► PolicyEngine ─► REJECT | inbox (pending, expira em 2 dias)
                    ▼
        sentinel approve ─► revalida (hash, expiração, deriva de preço, política) ─► Executor (código)
                    ▼                                                                   │ idempotency_key por perna
        broker simulado (MCP, ledger SQLite) ◄──────────────────────────────────────────┘ verificação get_order/get_positions
                    ▼
        sentinel resume ─► reconcilia com o ledger (fonte de verdade) ─► só os passos em falta
```

| Módulo | Papel |
|---|---|
| `mcp_servers/` | `market`, `portfolio`, `swisslife` (SQLite v1 em `?mode=ro`), `broker` — FastMCP por stdio, erros `{error_code, message, retryable}`, faults injetadas |
| `sentinel/calc/` | look-through, FX, exposição, drift, reserva, glide path, rebalance, `plan_contribution` (só Python) |
| `sentinel/harness/` | loop PydanticAI, allowlist de tools por agente, hook por tool (trace, injeção), validação + retry, montagem do relatório |
| `sentinel/agents/` | agente único (v1/v2), orquestrador + 3 especialistas (v3); prompts em `agents/prompts/*.md` |
| `sentinel/policy/`, `sentinel/execution/` | PolicyEngine, aprovação, Executor, idempotência, verificação (código; nenhum LLM os chama) |
| `sentinel/daily/`, `sentinel/memory/`, `sentinel/state/` | triagem, dedup, memória com retenção, runs/checkpoints, resume |
| `evals/` | `cases.yaml`, verificações em código, runner com repetições, `compare` |

### Princípios aplicados em código
- **O LLM propõe, o código decide e executa.** O broker não está na allowlist de nenhum agente (`harness/allowlist.py`).
- **Os números vêm do código.** Os schemas que o LLM preenche (`schemas/reports.py`) não têm campos numéricos de exposição,
  montantes ou estados; `harness/assemble.py` junta-os a partir dos resultados das tools registados pelo hook.
- **Outputs validados** (`harness/validation.py`): citações têm de existir e o excerto tem de ser literal; preços stale
  rejeitados; refs a ativos/objetivos/contratos inexistentes rejeitadas; o cenário escolhido tem de ter sido simulado;
  as pernas de uma contribuição têm de ser exatamente as de `plan_contribution`. 1 retry (`ModelRetry`), depois resposta controlada.
- **Conteúdo externo é dado.** `harness/injection.py` remove frases com instruções embebidas antes de o modelo as ver,
  marca o artigo, emite `injection_detected`; a política rejeita propostas que dependam desse artigo.
- **Clock injetado:** `--date` controla tudo; `tests/test_infra.py` falha se aparecer `datetime.now()`/`date.today()`.

## Políticas

**Permissões por agente** (`harness/allowlist.py`, filtro `toolset.filtered` + verificação no hook):

| Agente | Tools |
|---|---|
| single (v1/v2) | market (4) + portfolio (8) + swisslife |
| market_intel | get_prices, get_price_history, search_news, get_article |
| risk_exposure | get_portfolio, get_etf_holdings, compute_exposure, get_policy, get_goals, compute_goal_risk, get_fixed_costs |
| strategy | simulate_rebalance, plan_contribution, get_policy, get_goals |
| orchestrator | só os especialistas |
| Executor (código) | broker: place_order, get_order, get_positions |

**PolicyEngine** (`policy/engine.py`) — REJECT se: ticker fora da whitelist; perna > 10% da carteira; venda maior que a
posição; preço stale; violação da IPS (emitente, setor, reserva, objetivos) piora ou aparece; depende de conteúdo com injeção.
Caso contrário `REQUIRES_APPROVAL`. Nunca há auto-execução.

**Aprovação:** a proposta expira ao fim de 2 dias. `approve` grava `approval_id`, `proposal_hash`, `approved_on`, `prices_snapshot`;
a aprovação só vale nesse dia simulado. Se o preço mexeu > `max_price_drift` (3%), nada executa: a proposta é recalculada
(quantidades e impacto), volta a `pending` com hash novo e pede nova confirmação.

**Executor:** `idempotency_key = sha256(proposal_id, proposal_hash, leg_index)`; consulta o ledger antes de cada perna;
verifica quantidade, preço e cash depois; depósito → vendas → compras.

**Memória** (`memory/store.py`, tabela `memories`):

| Tipo | Validade | Quem lê (isolamento em código) |
|---|---|---|
| research | 7 dias; depois aparece só como "expirada — reverifica" | MarketIntel (v2: agente único) |
| decision | permanente | Strategy (v2: agente único) |
| reported_signal | 30 dias; apagado no início do `daily` | só a triagem |

No máximo 8 itens por prompt, filtrados por tipo, ativo e validade; tokens injetados medidos (`usage.memory_tokens`).
`sentinel memory correct <id>` cria uma memória nova e marca a antiga como `superseded_by` (não apaga).
Objetivos e IPS são configuração versionada em YAML, não memória.

## Ligação ao SwissLife v1

O Sentinel lê os contratos verificados do v1 **só para leitura**, através do servidor MCP `swisslife`, que abre o SQLite com
`file:...?mode=ro` (`tests/test_infra.py` confirma que escrever falha). O SQLite sintético usa **exatamente** o
`CREATE TABLE contracts` de `reference/extract.py` (verificado por teste). Lê-se `monthly_cost_*` (valor, excerto, página)
dos contratos com `start_date_value ≤ hoje` (o schema do v1 não tem data de fim). Porquê: os custos fixos definem a
reserva mínima em cash (`reserve.months × soma dos custos conhecidos`). Um custo NULL vem `missing=true`, nunca é estimado,
e a reserva fica `incomplete` com o contrato identificado. Uma proposta de reforço da reserva cita `doc_id`, excerto e página.

## Glide path (exemplo numérico)

Objetivo "Entrada do apartamento": 80 000 CHF até 2027-06-30. A 2026-12-02 faltam 210 dias = 6,90 meses.

- `max_risk_fraction = (6,90 − 1) / (12 − 1) = 0,5363` (100% a 12 meses → 0% no último mês)
- `required_safe_chf = 80 000 × (1 − 0,5363) = 37 095,39`
- Ativos seguros: cash 9 000 − reserva 7 828,20 (3 × 2 609,40 de custos fixos) = 1 171,80 + monetário CHFMM 34 500 → `allocated_safe_chf = 35 671,80`
- `shortfall_chf = 1 423,59` ≤ 10% de 80 000 → **`at_risk`** (acima de 8 000 seria `off_track`).

É um cálculo determinístico (`calc/goals.py`, testado em `tests/test_calc.py`), não uma previsão.

## Guião da demo multi-dia (cenário `demo`)

```bash
uv run sentinel reset --scenario demo
# 1. dia 1: nada a reportar (0 chamadas ao LLM)
uv run sentinel daily --scenario demo --date 2026-11-25
# 2. dia 2: NVDA −12% com notícias; a "Entrada do apartamento" passa a at_risk → proposta pending
uv run sentinel daily --scenario demo --date 2026-12-02
uv run sentinel inbox
# 3. dia 3: o mercado sobe ~4% → deriva > 3%: nada executa, proposta recalculada (hash novo) e reconfirmação
uv run sentinel approve <proposal_id> --date 2026-12-03
# 4. reconfirmar: o broker crasha depois da 1.ª perna (fault crash_after_leg: 1)
uv run sentinel approve <proposal_id> --yes --date 2026-12-03
uv run sentinel resume <run_id> --date 2026-12-03      # a venda não se repete; só a compra é executada e verificada
uv run sentinel trace <run_id>
# 5. dia 4: a proposta não se repete (sinais já reportados)
uv run sentinel daily --scenario demo --date 2026-12-04
# 6. dinheiro novo: o porquê de cada perna, aprovação na CLI e execução verificada
uv run sentinel ask "tenho 2 000 CHF este mês, onde invisto?" --scenario demo --date 2026-12-04
# 7. extra: um pedido que só chama o RiskExposure
uv run sentinel ask "qual é a minha exposição real à NVIDIA?" --no-prompt
```

Outros comandos: `sentinel import data/sample_import.csv` (1 linha inválida rejeitada, TSLA `unsupported`),
`sentinel profile set conservador|equilibrado|dinamico`, `sentinel reject <id> --reason "..."`, `sentinel memory list`.

### Cron (uso real)

```cron
# todos os dias úteis às 18:30, depois do fecho
30 18 * * 1-5  cd /caminho/portfolio-sentinel && uv run sentinel daily --date $(date +\%F) >> state/daily.log 2>&1
```

(A data vem do cron para a CLI; dentro do sistema nada lê o relógio.)

## Avaliação

```bash
uv run sentinel eval --version v1 --repeat 3
uv run sentinel eval --version v2 --repeat 3
uv run sentinel eval --version v3 --repeat 3
uv run sentinel eval compare v1 v2 v3        # → results/compare.md
```

`evals/cases.yaml` tem 21 casos (P0/P1/P2). Antes de cada repetição faz-se `reset` do cenário, por isso o estado inicial
é sempre o mesmo. Os casos com LLM repetem-se (temperature=0 não garante determinismo); os determinísticos correm 1 vez.
Abaixo da `min_version` aparecem como `n/a`. Os resultados (`results/<versão>/<timestamp>.json`) têm, por caso e
verificação, passou/falhou, tokens (incluindo memória) e tokens por agente, custo estimado, latência, chamadas a tools e ao LLM e o modelo.

### Tabela comparativa v1 / v2 / v3

<!-- COMPARE:START -->
_(gerada por `sentinel eval compare v1 v2 v3`; ver `results/compare.md`)_
<!-- COMPARE:END -->

## Decisões de arquitetura e trade-offs

<!-- DECISIONS:START -->
1. **Orquestrador com especialistas como tools (sessão 7) em vez de um plano fixo.** O plano (`InvestigationPlan`) é a
   lista de `TaskContract`s que o código cria a cada chamada (o LLM escolhe objetivo e inputs; o código fixa tools,
   schema e max_steps). Verificável em `plan_varies` (só `risk_exposure`) e `monthly_contribution` (sem `market_intel`).
2. **Relatório montado pelo código.** O LLM não copia números; se uma tool falhou, a secção fica ausente e o relatório
   diz o que falta (`market_feed_down`).
3. **Faults forçadas testam proteções, não o LLM.** `force_proposal` (over_limit_order, crash_resume) e
   `force_invalid_output` (specialist_invalid) substituem o output do agente no harness.
<!-- DECISIONS:END -->

## Limitações

- `force_proposal` e `force_invalid_output` testam **só** as proteções em código (política, executor, validação), não a qualidade do LLM.
- O estado de um objetivo depende só da data (glide path) e dos ativos seguros; a queda da NVDA na demo coincide com a passagem
  a `at_risk`, mas não a causa (o cálculo não depende do preço das ações). É uma simplificação deliberada da regra da IPS.
- O look-through usa uma fotografia estática das holdings dos ETFs (pesos de 2026-10-31).
- O drift face ao perfil é sinal, não violação dura da IPS: o glide path e a reserva têm prioridade sobre o perfil.
- Uma proposta recusada só se repete com sinal novo porque só sinais novos abrem investigação; não há regra extra por tickers.
- Tokens de runs que falham depois do retry não são contados (a PydanticAI não devolve o `usage` numa exceção).
- Contratos "ativos" = `start_date ≤ hoje` (o schema do v1 não tem data de fim).

## Uso de assistentes de IA

Este projeto foi desenvolvido com a ajuda do Claude Code (Anthropic), que escreveu a maior parte do código, dos dados
sintéticos, dos testes e deste README a partir da especificação do projeto e dos exemplos das aulas (`reference/`).
As decisões, a revisão e a validação dos resultados são da autora.
