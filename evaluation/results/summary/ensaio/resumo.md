# Resumo dos resultados (ENSAIO)

Gerado em 2026-11-21T19:02:44.867Z a partir de `C:\Users\Márcia Martins\OneDrive\Desktop\UFC\TCC\projeto\evaluation\results\raw`. Números como medidos, sem interpretação.

## E1 – Resolvedor de pacotes

| Condição | Categoria | n | Acurácia | Alucinação | Recusa correta | Consistência | Tempo médio (s) |
|---|---|---|---|---|---|---|---|
| Com busca | Óbvio | 1 | 100,0% | 0,0% | -- | -- | 0,73 (--) |
| Com busca | Informal | 1 | 100,0% | 0,0% | -- | -- | 1,63 (--) |
| Com busca | Ambíguo | 1 | 0,0% | 0,0% | -- | -- | 1,70 (--) |
| Com busca | Inexistente | 1 | 100,0% | -- | 100,0% | -- | 53,29 (--) |
| Com busca | Total | 4 | 75,0% | 0,0% | 100,0% | -- | 14,34 (25,97) |
| Só LLM | Óbvio | 1 | 100,0% | 0,0% | -- | -- | 9,29 (--) |
| Só LLM | Informal | 1 | 100,0% | 0,0% | -- | -- | 7,90 (--) |
| Só LLM | Ambíguo | 1 | 0,0% | 100,0% | -- | -- | 11,44 (--) |
| Só LLM | Inexistente | 1 | 0,0% | 100,0% | 0,0% | -- | 9,66 (--) |
| Só LLM | Total | 4 | 50,0% | 50,0% | 0,0% | -- | 9,57 (1,46) |

## E2 – Sincronização

| N | Execução | Repetições | Média (min) | DP (min) | Mín. (min) | Máx. (min) |
|---|---|---|---|---|---|---|
| 1 | Primeira | 1 | 8,11 | -- | 8,11 | 8,11 |
| 1 | Reexecução | 1 | 3,42 | -- | 3,42 | 3,42 |

Taxa de sucesso geral (primeira execução): 90,9% (10/11 instalações).
Instalações sem sucesso: 1 (detalhes em e2_falhas.csv).
Idempotência N=1: changed=0 e failed=0 em 0,0% das reexecuções; todas já instaladas em 0,0%; changed médio no recap 5,0.

