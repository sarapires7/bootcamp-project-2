# Comparação de versões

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
