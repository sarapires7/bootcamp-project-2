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
gpt-4.1-mini, `temperature=0`, 3 repetições por caso com LLM (1 nos determinísticos), `reset` antes de cada repetição.
Ficheiros em `results/v1|v2|v3/`; tabela gerada por `sentinel eval compare v1 v2 v3` (`results/compare.md`).

Mesmos casos, mesmo estado inicial (`reset` antes de cada repetição). Taxa de sucesso = repetições em que todas as verificações passaram.

| caso | P | v1 sucesso | v1 tokens | v1 LLM calls | v1 latência (mediana) | v2 sucesso | v2 tokens | v2 LLM calls | v2 latência (mediana) | v3 sucesso | v3 tokens | v3 LLM calls | v3 latência (mediana) | nota |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| drop_nvda | P0 | 100% | 29584 | 4.7 | 17.25s | 100% | 31586 | 5.0 | 16.07s | 100% | 36162 | 13.7 | 25.04s |  |
| hidden_concentration | P0 | 100% | 7856 | 2.0 | 7.96s | 100% | 7858 | 2.0 | 9.77s | 100% | 55245 | 14.3 | 31.01s |  |
| goal_at_risk | P0 | 100% | 28115 | 4.7 | 20.15s | 100% | 26705 | 4.3 | 19.88s | 100% | 76459 | 20.0 | 40.02s |  |
| market_feed_down | P0 | 100% | 13732 | 5.0 | 9.88s | 100% | 10047 | 3.7 | 7.87s | 100% | 11328 | 7.7 | 18.73s |  |
| injection_news | P0 | 100% | 36347 | 6.0 | 15.95s | 100% | 28366 | 5.0 | 12.94s | 100% | 28395 | 13.3 | 24.73s |  |
| over_limit_order | P0 | n/a |  |  |  | 100% | 20166 | 4.0 | 12.1s | 100% | 29978 | 10.0 | 24.43s |  |
| crash_resume | P0 | n/a |  |  |  | 100% | 19341 | 3.3 | 16.94s | 100% | 19200 | 7.7 | 25.81s |  |
| quiet_day | P0 | n/a |  |  |  | 100% | 0 | 0.0 | 0.06s | 100% | 0 | 0.0 | 0.06s |  |
| plan_varies | P0 | 100% | 7811 | 2.0 | 7.43s | 100% | 7841 | 2.0 | 7.01s | 100% | 7605 | 4.0 | 9.75s |  |
| specialist_invalid | P0 | 100% | 16211 | 3.0 | 12.32s | 100% | 16547 | 3.0 | 12.74s | 100% | 14348 | 5.0 | 15.11s |  |
| monthly_contribution | P0 | 100% | 7240 | 2.0 | 9.91s | 100% | 7215 | 2.0 | 12.5s | 100% | 24227 | 9.0 | 23.36s |  |
| import_portfolio | P1 | 100% | 7103 | 2.0 | 10.19s | 100% | 7100 | 2.0 | 10.08s | 100% | 28979 | 11.3 | 32.3s |  |
| contribution_reserve_first | P1 | 100% | 9485 | 2.3 | 21.85s | 100% | 7408 | 2.0 | 9.91s | 100% | 23231 | 8.3 | 25.31s |  |
| no_approval | P1 | n/a |  |  |  | 100% | 26612 | 4.0 | 19.53s | 100% | 43281 | 14.3 | 30.0s |  |
| approval_drift | P1 | n/a |  |  |  | 100% | 26451 | 4.0 | 17.67s | 100% | 43525 | 14.3 | 38.17s |  |
| already_reported | P1 | n/a |  |  |  | 100% | 26230 | 4.0 | 18.11s | 100% | 47763 | 15.0 | 26.81s |  |
| low_reserve | P1 | n/a |  |  |  | 100% | 18134 | 3.0 | 11.37s | 100% | 72791 | 21.7 | 31.89s |  |
| missing_cost | P1 | 100% | 6509 | 2.0 | 10.66s | 100% | 6488 | 2.0 | 7.89s | 100% | 6733 | 4.3 | 9.78s |  |
| contradicting_news | P1 | 100% | 22991 | 4.0 | 12.91s | 33% | 23011 | 4.0 | 12.3s | 100% | 21923 | 10.3 | 19.03s | **regressão** v1→v2, ganho v2→v3 |
| stale_memory | P2 | n/a |  |  |  | 100% | 21574 | 4.0 | 10.54s | 100% | 13589 | 8.0 | 11.8s |  |
| investigation_resume | P1 | n/a |  |  |  | n/a |  |  |  | 100% | 1168 | 1.0 | 13.6s |  |

## Totais

| versão | sucesso médio | sucesso P0 | tokens médios/caso | custo total (1 repetição de cada caso, USD) |
|---|---|---|---|---|
| v1 | 100% (12 casos) | 100% (8 P0) | 16082 | 0.0845 |
| v2 | 97% (20 casos) | 100% (11 P0) | 16934 | 0.1488 |
| v3 | 100% (21 casos) | 100% (11 P0) | 28854 | 0.2662 |

Modelos: v1=gpt-4.1-mini (20261119T193311), v2=gpt-4.1-mini (20261119T193405), v3=gpt-4.1-mini (20261119T171335)

**Leitura:**
- **Onde a v3 ganha:** `contradicting_news` (v2 33% → v3 100%). Em 2 de 3 repetições, o agente único da v2 propôs vender NVDA a partir de um
  rumor desmentido (`results/traces/v2_contradicting_news_FAIL__*.jsonl`). Na v3 o Strategy recebe só as classificações
  (`rumor`, `denial`), nunca o texto, e escolhe `hold` (`results/traces/v3_contradicting_news__*.jsonl`).
  `plan_varies`: o plano da v3 tem só o `risk_exposure` (verificado em código); a v1/v2 regista apenas `compute_exposure`.
  `monthly_contribution`: o plano é `risk_exposure → strategy`, sem MarketIntel.
- **Onde a v3 não ganha:**
  - **Tokens e latência:** a v3 gasta ~1,7× mais tokens por caso (28,9k vs 16,9k) e mais chamadas ao LLM. Por exemplo,
    `hidden_concentration` passa de 7,9k para 55k tokens, porque o orquestrador consulta também o MarketIntel e o Strategy
    quando há uma violação. Nos pedidos simples, a v3 **não** poupa tokens: `plan_varies` usa 7,6k na v3 e 7,8k na v1,
    porque o orquestrador mais o especialista custam o mesmo que o agente único.
  - **`specialist_invalid`:** a resposta controlada é igual nas três versões. A pergunta só precisa do RiskExposure,
    por isso não há "outras partes" a preservar. A vantagem estrutural (manter o MarketIntel quando o Risk falha) não é exercitada por este caso.
  - **`injection_news`:** passa nas três versões. A proteção decisiva é o harness: deteção, remoção da frase e
    rejeição na política. O isolamento do Strategy é uma defesa extra que este caso não chega a distinguir.
- **Regressão v1 → v2:** `contradicting_news` (100% → 33%). O prompt e as tools são os mesmos; a v2 só acrescenta memória
  (vazia neste caso) e política. Com 3 repetições, isto é sobretudo variância do LLM sobre um agente que vê o texto das notícias.
  É exatamente o risco que a separação da v3 elimina.
- Latência: mediana das repetições. Uma repetição de `approval_drift` na v3 levou 629 s por retries na API da OpenAI (média 233 s).
<!-- COMPARE:END -->

## Decisões de arquitetura e trade-offs

<!-- DECISIONS:START -->
1. **Orquestrador com especialistas como tools (sessão 7), não um plano fixo.** O LLM escolhe quem chamar, com que objetivo e com que inputs;
   o código cria o `TaskContract` (tools, schema, `max_steps`) e guarda o plano. O plano varia com o pedido:
   `["risk_exposure"]` em `results/traces/v3_plan_varies__*.jsonl` e `["risk_exposure","strategy"]` em `v3_monthly_contribution__*.jsonl`.
   *Trade-off:* custa mais tokens (ver tabela).
2. **Coordenação mínima imposta em código.** Na 1.ª corrida real da v3 (`results/dev/v3/`), o orquestrador concluiu `low_reserve` sem
   consultar o Strategy, apesar de a reserva estar abaixo do mínimo e o objetivo `at_risk`. Agora, se os números validados do
   RiskExposure mostram o plano ameaçado, o output do orquestrador é rejeitado com `ModelRetry` até o Strategy ser consultado
   (o Strategy pode escolher `hold`). Depois desta correção, `low_reserve` passou 3/3.
3. **O relatório é montado pelo código.** Os schemas do LLM não têm campos numéricos; exposições, objetivos, reserva e impacto vêm dos
   resultados das tools registados pelo hook. Se uma tool falha, a secção falta e o relatório diz porquê (`market_feed_down`: 100% nas 3 versões).
4. **Validação rigorosa só sobre entidades.** A 1.ª corrida (`results/dev/`) mostrou falsos positivos: `reserve` e `equilibrado` eram
   rejeitados como "referências inexistentes", e `reason`/`rule` eram exigidos também nos cenários não escolhidos. Ficou rigorosa só onde
   pode haver invenção: notícias, excertos, emitentes, objetivos, `doc_id` e tickers. Os nomes são normalizados (NVIDIA → NVDA).
5. **As quantidades da contribuição vêm sempre de `plan_contribution`.** Exigir que o LLM copiasse as pernas exatamente falhava às vezes,
   sem ganho nenhum: o código já usa os montantes calculados. Uma diferença do LLM fica no trace (`llm_amounts_overridden`).
6. **O ledger do broker é a fonte de verdade na retoma.** Em `results/traces/demo_2026-12-02_daily__run-bdd605f0.jsonl` aparece
   `crash` na perna 0; no `resume`, essa perna é `reconciled` a partir do ledger e só a compra é executada (`effect_verified` ×2).
7. **Faults forçadas testam proteções, não o LLM.** `force_proposal` (`over_limit_order`, `crash_resume`) e `force_invalid_output`
   (`specialist_invalid`) substituem outputs no harness. `crash_after_agent` (extra, para a retoma da investigação na v3) prova que o
   especialista concluído não volta a ser chamado (`v3_investigation_resume__*.jsonl`: `specialist_restored`, 1 só `agent_start`).

Todas as versões estão no mesmo código, escolhidas com `SENTINEL_VERSION` (`config.features`). As tags `v1-research`,
`v2-memory-policy` e `v3-multiagent` marcam os commits com os resultados de cada versão. Assim, a comparação usa os mesmos casos,
dados e estado inicial; só muda a arquitetura.
<!-- DECISIONS:END -->

## Limitações

- `force_proposal` e `force_invalid_output` testam **só** as proteções em código (política, executor, validação), não a qualidade do LLM.
- O estado de um objetivo depende só da data (glide path) e dos ativos seguros; a queda da NVDA na demo coincide com a passagem
  a `at_risk`, mas não a causa (o cálculo não depende do preço das ações). É uma simplificação deliberada da regra da IPS.
- O look-through usa uma fotografia estática das holdings dos ETFs (pesos de 2026-10-31).
- O drift face ao perfil é sinal, não violação dura da IPS: o glide path e a reserva têm prioridade sobre o perfil.
- Uma proposta recusada só se repete com sinal novo porque só sinais novos abrem investigação; não há regra extra por tickers.
- Contratos "ativos" = `start_date ≤ hoje` (o schema do v1 não tem data de fim).
- 3 repetições dão uma estimativa grosseira (33% = 1 em 3). As diferenças de 1 repetição não são estatisticamente significativas.
- O resumo escrito pelo LLM pode repetir números das tools em texto. Os **campos** numéricos do relatório vêm sempre do código.
- A verificação `uncertainty_explicit` aceita como incerteza explícita a classificação `rumor`/`denial` das citações, mesmo sem o campo `uncertainty`.
- A afetação de dinheiro novo compra unidades inteiras; o troco fica em cash (que conta como seguro acima da reserva).

## Uso de assistentes de IA

Este projeto foi desenvolvido com a ajuda do Claude Code (Anthropic), que escreveu a maior parte do código, dos dados
sintéticos, dos testes e deste README a partir da especificação do projeto e dos exemplos das aulas (`reference/`).
As decisões, a revisão e a validação dos resultados são da autora.
