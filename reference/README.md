# reference/ (só leitura, não importado)

Código das aulas do bootcamp (sessões 1–8) e o `extract.py` do SwissLife Assistant (v1),
copiados como referência de padrões. Nenhum módulo do Sentinel importa daqui.

| Pasta | Padrão reutilizado |
|---|---|
| s1/harness.py | harness PydanticAI e `ModelRetry` |
| s2/actions.py | seleção de tools e idempotência |
| s3/gateway.py | gatekeeper MCP (allowlist em código) |
| s4/ | escrita e leitura de memória |
| s5/hooks.py | hooks antes/depois das tools |
| s6/suite.py | comparação de versões com repetições |
| s7/orchestrator.py | orquestrador com especialistas como tools |
| s8/resume.py | retoma sem repetir efeitos |
| extract.py | `CREATE TABLE contracts` do v1 (usado tal e qual em `scripts/make_v1_db.py`) |
