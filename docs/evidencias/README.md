# Evidências

O que cada evidência prova e onde ela está.

| Evidência | O que prova | Arquivo ou link |
|---|---|---|
| Agent gate reprovando uma regressão | A mudança deixa de escalar falsificado e fraude do vendedor para um humano. A média de roteamento fica em 91%, mas `falsificado` cai de 90% para 0%: o gate reprova, e o check obrigatório bloqueia o merge | [PR #2](https://github.com/mlpelegrini/fiap-poc-multi-agents/pull/2), aberto por [`demonstrar_regressao.sh`](../../demonstrar_regressao.sh); [tabela do gate](agent-gate-pr2-reprovado.png), [checks e merge bloqueado](agent-gate-pr2-merge-bloqueado.png) |
| Promoção para prod | A mesma imagem (digest) passa por staging, espera a aprovação humana e vai para prod com canário | [`promocao-prod-2026-12-10.md`](promocao-prod-2026-12-10.md), [`promocao-prod-2026-12-10.gif`](promocao-prod-2026-12-10.gif), [execução do `cd`](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48611317812) |
| Teste ponta a ponta em staging | Jornadas do cliente e do operador no ambiente publicado, com o LLM real: 13/13 | [`teste-staging-2026-12-10.md`](teste-staging-2026-12-10.md), [cliente](teste-staging-cliente-2026-12-10.gif), [operador](teste-staging-operador-2026-12-10.gif) |
| Teste ponta a ponta em prod | As mesmas jornadas em produção: 13/13 | [`promocao-prod-2026-12-10.md`](promocao-prod-2026-12-10.md), [cliente](teste-prod-cliente-2026-12-10.gif), [operador](teste-prod-operador-2026-12-10.gif) |
| Agent gate na base completa | Acerto por categoria, adversariais, `ERRO` e "não sei" medidos na `main` | Resumo da [execução 48611317733](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48611317733) |
| Métricas da esteira | SLIs medidos pela API do GitHub | [`docs/metricas.md`](../metricas.md), workflow `metricas` |
| Painel e alarmes de SLO em prod | Os 4 alarmes (rollback por 5xx do ALB e da aplicação, SLO de disponibilidade e de latência) em OK; requisições, 5xx, latência p50/p95/p99 contra o SLO de 1,5 s, CPU e memória das tasks e do banco, nas últimas 3 horas | [Alarmes e gráficos](cloudwatch-prod-slos-2026-12-10.png), [saturação](cloudwatch-prod-servico-2026-12-10.png) |

Observação sobre a captura do PR #2: a `main` andou depois da demonstração, e o GitHub também mostra um conflito em
`src/application/classifier.py`. O bloqueio pelo gate é independente disso: o check `Agent gate` é obrigatório
(*Required*) e está reprovado.
