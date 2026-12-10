# Evidências

O que cada evidência prova e onde ela está.

| Evidência | O que prova | Arquivo ou link |
|---|---|---|
| Agent gate reprovando uma regressão | O gate mede a queda por categoria e o ruleset da `main` bloqueia o merge | [PR #2](https://github.com/mlpelegrini/fiap-poc-multi-agents/pull/2), aberto por [`demonstrar_regressao.sh`](../../demonstrar_regressao.sh) |
| Promoção para prod | A mesma imagem (digest) passa por staging, espera a aprovação humana e vai para prod com canário | [`promocao-prod-2026-12-10.md`](promocao-prod-2026-12-10.md), [`promocao-prod-2026-12-10.gif`](promocao-prod-2026-12-10.gif), [execução do `cd`](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48611317812) |
| Teste ponta a ponta em staging | Jornadas do cliente e do operador no ambiente publicado, com o LLM real: 13/13 | [`teste-staging-2026-12-10.md`](teste-staging-2026-12-10.md), [cliente](teste-staging-cliente-2026-12-10.gif), [operador](teste-staging-operador-2026-12-10.gif) |
| Teste ponta a ponta em prod | As mesmas jornadas em produção: 13/13 | [`promocao-prod-2026-12-10.md`](promocao-prod-2026-12-10.md), [cliente](teste-prod-cliente-2026-12-10.gif), [operador](teste-prod-operador-2026-12-10.gif) |
| Agent gate na base completa | Acerto por categoria, adversariais, `ERRO` e "não sei" medidos na `main` | Resumo da [execução 48611317733](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48611317733) |
| Métricas da esteira | SLIs medidos pela API do GitHub | [`docs/metricas.md`](../metricas.md), workflow `metricas` |
| Painel e alarmes de SLO em prod | Os 4 alarmes (rollback por 5xx do ALB e da aplicação, SLO de disponibilidade e de latência) em OK; requisições, 5xx, latência p50/p95/p99 contra o SLO de 1,5 s, CPU e memória das tasks e do banco, nas últimas 3 horas | [Alarmes e gráficos](cloudwatch-prod-slos-2026-12-10.png), [saturação](cloudwatch-prod-servico-2026-12-10.png) |

## A capturar
- Captura do PR #2 com o check do agent gate reprovado e o merge bloqueado.
