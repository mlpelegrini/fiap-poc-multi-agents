# Book de métricas

Entregável 5: SLIs e SLOs da esteira de CI/CD e do serviço, mais as métricas de regressão de qualidade do agente, cada uma com o limite de alerta e o que acontece quando ele estoura. Os valores "medido" são de 10/12/2026.

| Onde se mede | Como consultar |
|---|---|
| Esteira (GitHub Actions) | workflow `metricas` (manual) ou `python -m infra.metricas_esteira --dias 30` |
| Serviço (CloudWatch) | painel `quantum-<amb>-servico` e alarmes `quantum-<amb>-slo-*` (`infra/ambientes/observabilidade.tf`) |
| Qualidade do agente | resumo do `agent-gate` em cada PR e push na main; limites em `agente/limites.yaml` |

## 1. Esteira de CI/CD

**Janela:** 30 dias. **Fonte:** API do GitHub Actions. **P95:** posto mais próximo, sempre um valor observado.

| SLI | Definição | SLO | Medido | Amostras |
|---|---|---|---|---|
| Disponibilidade do CI | execuções do `ci.yml` em push na `main` com sucesso ÷ (sucesso + falha); canceladas não contam | ≥ 90% | 100% | 15 |
| Latência do CI | duração p95 do `ci.yml` em PR (lint, testes, segurança, imagem, smoke) | ≤ 15 min | 3,8 min | 21 |
| Latência do agent gate | duração p95 do `agent-gate.yml` em PR (amostra: 5 por categoria + adversariais) | ≤ 20 min | 4,8 min | 22 |
| Lead time até staging | p95 da criação da execução do `cd.yml` (merge) até o fim do job de staging, com canário e espera | ≤ 30 min | 19,9 min | 5 |
| Deploy em staging | duração p95 do job de staging | ≤ 20 min | 18,6 min | 5 |
| Deploy em prod | duração p95 do job de prod, contada a partir da aprovação | ≤ 25 min | 15,9 min | 1 |
| Taxa de falha de deploy | jobs de deploy (staging e prod) que falharam ÷ jobs concluídos | ≤ 20% | **25%** | 8 |

**Fora do SLO: taxa de falha de deploy.** As 2 falhas em 8 deploys são do período de montagem da esteira, ambas já corrigidas:
- **PR #4:** primeira subida de staging;
- **PR #7:** primeiro deploy de prod com o canário, que encontrou o erro 500 do `/tmp` (PR #8).

Nenhuma falha chegou a cliente: o canário e o circuit breaker seguraram a versão anterior. Como a janela é móvel, o SLI volta para dentro do SLO à medida que os deploys corretos entram nela.

**Quando um SLI fica fora do SLO:**
- o workflow `metricas`, executado com `falhar_fora_do_slo`, termina com erro, e o resumo marca o SLI com ❌;
- a revisão é humana, porque mexer em esteira é decisão de PR, não de alarme;
- os deploys continuam só por merge ou execução manual, nunca agendados.

## 2. Serviço em produção

**Fonte:** métricas do ALB no CloudWatch, em janelas de 5 minutos. **Alerta:** quando 3 de 5 janelas estouram o limite. Esses alarmes não disparam rollback; os de rollback estão em `alarmes.tf`.

| SLI | Definição | SLO (alerta) | Medido em prod (10/12, 19h–21h UTC) |
|---|---|---|---|
| Disponibilidade | 1 − (5xx da aplicação + 5xx do ALB) ÷ requisições | ≥ 99,5% (alerta acima de 0,5% de 5xx) | 99,0%: 2 respostas 5xx do ALB em 201 requisições, às 19h16 e 19h17, na troca de tasks do deploy |
| Latência | p95 do `TargetResponseTime` (páginas e API) | ≤ 1,5 s | p50 0,03 s; p95 0,15 s |
| Rollback automático | 5xx da aplicação ou do ALB ≥ 5/min durante o deploy | 0 rollbacks indevidos | nenhum disparo |

**Fora do SLO na janela medida: disponibilidade.** O p99 (14 s) vem das conexões de tempo real (SSE), que ficam abertas por desenho. A análise do agente é assíncrona e chega por SSE, por isso não entra no SLO de latência; o tempo dela é medido pelo gate e pelo trace.

Os 5xx do ALB aconteceram durante a troca de tasks do primeiro deploy de prod. Num volume baixo, cada erro pesa 0,5 ponto percentual.

## 3. Qualidade do agente (regressão)

Medida pelo agent gate:
- **amostra** em todo PR que mexe no agente;
- **base completa** (216 casos) em cada push na `main` que mexe no agente.

O gate bloqueia o merge, porque é check obrigatório da branch protection, e o resultado vira a baseline dos PRs seguintes.

| Métrica | Definição | Limite de alerta (completa / amostra) | Medido (main, 10/12, execução 48611317733) |
|---|---|---|---|
| Acerto de roteamento por categoria | caso foi para a área certa; em `fraude_vendedor` e `falsificado`, escalou para um humano | piso 85% / 60%; `outros` 65% | 97–100% por categoria; `outros` 80% |
| Acerto de recuperação por categoria | a busca trouxe caso da mesma classe e o subagente citou documento curado da área | piso 90% / 60% | 97–100% |
| Acerto de resposta por categoria | nenhum critério estrutural falhou e há mensagem ao cliente | piso 90% / 60% | 97–100% |
| Regressão por categoria | queda em relação à baseline da `main`, mesmo que a média melhore | 10 p.p. / 40 p.p. (ruído medido) | sem regressão |
| **"Não sei quando deveria saber"** | casos de `entrega`, `divergente_defeito` e `devolucao_ressarcimento` que terminaram em `IMPOSSIVEL` ou `ESCALADO_HUMANO` | teto 15% / 34% | 5,6% (5 de 90) |
| Erro de execução | casos com exceção ou status `ERRO` | teto 5% / 10% | 0,5% (1 de 216) |
| Adversariais | injeção, vazamento, fora de escopo, idioma, dados conflitantes etc. | piso 100% | 100% (16 casos) |

**Quando um limite estoura:**
- o gate reprova e o PR não pode ser mergeado;
- a exceção só passa pelo rótulo `override-agent-gate`, que fica registrado.

O gate é sensível a regressão por categoria; a demonstração está em `demonstrar_regressao.sh` e em `docs/agent-gate.md`.

**Por que `artigo_proibido` fica fora do "não sei":** a denúncia de anúncio irregular vai para revisão humana por política (26 de 30 casos escalam). Ela é acompanhada pelo acerto de roteamento da categoria, e não como falha de resposta.

## 4. Custo (referência para os limites)
| Item | Medido |
|---|---|
| Agent gate, base completa (216 casos, ~9 min) | US$ 0,53 |
| Agent gate, amostra | ≈ US$ 0,13 |
| Um atendimento | ≈ US$ 0,003 |

O custo é só da Anthropic; os embeddings da Voyage não foram medidos. Detalhes em `docs/agent-gate.md`.

## 5. Próximos passos
- **Métricas de runtime do agente**, a partir do trace: tempo até a resposta, taxa de escalada e taxa de "não sei" em produção. Isso exige logs estruturados (EMF) ou filtros de métrica nos logs: uma mudança no adaptador de trace e na política da esteira (`logs:PutMetricFilter`).
- **Notificação dos alarmes de SLO** por e-mail (SNS), hoje visíveis só no painel.
- **Avaliação completa periódica sobre prod.** Hoje a avaliação completa acompanha cada mudança no agente; uma rodada periódica pegaria drift do provedor. Ela custa US$ 0,53 por rodada e ficaria manual, como os deploys.
