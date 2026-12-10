# Plano de testes

Plano gerado com IA, como pede o enunciado. Os prompts, reproduzidos literalmente, estão em [`docs/testes/prompts/`](testes/prompts/):

| Prompt | Gera |
|---|---|
| [01, unitários e contrato](testes/prompts/01-unitarios-e-contrato.md) | seção 1 |
| [02, eval (agent gate)](testes/prompts/02-eval-agent-gate.md) | seção 2 |
| [03, ponta a ponta no navegador](testes/prompts/03-e2e-navegador.md) | seção 3 |

As camadas se completam. Cada uma tem um papel e não substitui as outras:

| Camada | Quando roda | LLM | Bloqueia | Cobre |
|---|---|---|---|---|
| 1. Unitários e contrato | todo PR e push (`ci.yml`) | falso, roteirizado | merge | código, regras, contratos das portas, IaC |
| 1b. Smoke do contrato `atender()` | todo PR (`ci.yml`) | Ollama no runner | merge | contrato do template e esteira, sem medir qualidade |
| 2. Eval (agent gate) | PR que mexe no agente; push na `main` (`agent-gate.yml`) | o de produção (Anthropic + Voyage) | merge | qualidade por categoria e camada |
| 2b. Smoke do deploy | cada deploy (`implantar.yml`) | não | promoção | URL pública, `/health/ready`, `/help`, `/api/atender` sem token |
| 3. Ponta a ponta no navegador | depois de um deploy relevante | o de produção | — (manual) | jornada real do cliente e do operador |

## 1. Unitários e de contrato

Rodam sem chave e sem rede: `pytest tests/unit tests/contract agente/tests` e `lint-imports`. No CI, os contratos de persistência rodam também contra PostgreSQL (service container).

| Camada | O que precisa garantir | Onde está |
|---|---|---|
| Domínio | status e regras de transição, áreas por classe, lacunas, limiares, HITL, coerência da resposta; sem I/O | `tests/unit/test_domain_*.py` (15 arquivos) |
| Aplicação | classificador com tool calls, subagentes com RAG (inclui corrida entre chamados simultâneos), compositor, nova tentativa com o motivo da recusa, agente de atendimento, ações do operador, envio de mensagem, com LLM falso (`tests/fakes/llm.py`) | `test_classifier*`, `test_area_agent*`, `test_composer`, `test_prompting`, `test_agente_atendimento`, `test_process_ticket*`, `test_acoes_operador`, `test_enviar_mensagem*` |
| Portas (contrato) | todo adaptador passa no mesmo teste da porta: LLM, embeddings, base de conhecimento, retriever, repositórios, eventos, trace (SQLite e PostgreSQL), handler | `tests/contract/` (10 arquivos) |
| Adaptadores de entrada | rotas web do cliente e do operador, sessão, SSE com encerramento gracioso, `/api/atender` com token, CLI, contrato `atender()` do template | `test_web_*`, `test_sse`, `test_cli`, `test_atender_contrato`, `agente/tests/test_atender.py` |
| Adaptadores de saída | LLM OpenAI e Anthropic (tools estritas, decodificação, erro vira `LLMError`), embeddings, trace JSONL e composto, migrações SQLite e PostgreSQL, seed idempotente | `test_llm_adapters`, `test_embedding_*`, `test_*trace*`, `test_sqlite_migracoes`, `test_postgres_db`, `test_seed*` |
| Composição e container | configuração validada com mensagem clara, falha rápida sem `LLM_PROVIDER` na nuvem, host e porta, credenciais do operador, execução somente leitura | `test_bootstrap_*`, `test_entrypoint`, `test_execucao_em_container` |
| Esteira e IaC | políticas IAM sem curinga em action, segredo publicado sem aparecer em log, GitOps validado (hash dos prompts igual ao do Terraform), SLIs da esteira, critérios do gate | `test_politicas*`, `test_publicar_segredo`, `test_gitops`, `test_metricas_esteira`, `agente/tests/test_agent_gate.py` |
| Arquitetura | domínio não depende de aplicação, portas ou adaptadores; aplicação não depende de adaptadores | `lint-imports` (`pyproject.toml`), `test_architecture` |

**Invariantes, em todo PR:**
- o CSV original da base é verificado byte a byte (`tests/csv.sha256`);
- nenhuma chave aparece em `repr`, log ou dump da configuração;
- não há vazamento entre clientes ou atendimentos (`test_casos_web_cliente`, `test_web_cliente`, `test_casos_de_uso_atendimento`);
- com o provedor fora, o status é honesto (`ERRO` ou pendência), nunca uma resposta inventada.

**O que não é responsabilidade desta camada:** a qualidade da resposta do LLM (fica no eval) e o comportamento no ambiente publicado (fica no smoke e no E2E).

**Testes de integração com LLM real** (`tests/integration/`, 16 testes) rodam só com chave, sob demanda. Servem para diagnosticar o adaptador, não para bloquear o merge.

## 2. Eval (agent gate)

Critério, medição e calibração em [`docs/agent-gate.md`](agent-gate.md); métricas e limites em [`docs/metricas.md`](metricas.md).

| Item | Definição |
|---|---|
| Conjunto | 200 chamados reais rotulados (7 classes) + 16 adversariais (`avaliacao/casos.json`). Cada chamado é excluído da própria recuperação, senão o gate mediria memorização. O golden do template (`agente/golden/chamados.csv`) é derivado por script e conferido no CI |
| Camadas por caso | **roteamento:** área certa; em `fraude_vendedor` e `falsificado`, escalada humana; em `outros`, sem rota ou pedido de esclarecimento. **Recuperação:** caso da mesma classe e documento curado da área citado. **Resposta:** nenhum critério estrutural falhou e há mensagem |
| Limites por categoria (`agente/limites.yaml`) | piso por categoria e camada; tolerância de queda em relação à baseline da `main`; adversariais com piso de 100%; teto de `ERRO`; teto de "não sei quando deveria saber". **Reprova se qualquer categoria cair, mesmo que a média melhore** |
| Modos | **amostra** (PR): 5 por classe, semente 42, + adversariais, ≈ 5 min, ≈ US$ 0,13. **Completa** (push na `main`): 216 casos, ≈ 9 min, US$ 0,53; o resultado vira a baseline |
| Não determinismo | base completa rodada 2× na calibração: no máximo 2 de 30 casos mudaram por categoria. Pisos = pior medido − 5 a 10 p.p.; a tolerância da amostra cobre 2 de 5 casos |
| LLM | o de produção, porque os limiares foram calibrados para ele. Ollama só no smoke do contrato `atender()`: um modelo de 3B não mede a qualidade do sistema |
| Regressão demonstrada | `demonstrar_regressao.sh` abre um PR que reduz de propósito as escaladas para humano; o gate reprova e a branch protection bloqueia o merge (PR #2, mantido aberto como evidência) |

**O que o eval não cobre:** a jornada no ambiente publicado (permissões do container, credenciais, rede, WAF). Isso fica na camada 3: o erro 500 do `/tmp` e o 401 do provedor passaram pelo gate e foram achados no navegador.

## 3. Ponta a ponta no navegador

Plano completo em [`docs/testes/plano-teste-staging.md`](testes/plano-teste-staging.md): 13 casos, executados pelo Claude in Chrome contra a URL pública.

| Grupo | Casos |
|---|---|
| Cliente | CT01 acesso protegido, CT02 entrar, CT03 pedidos e rastreio, CT04 chamado de entrega, CT05 continuação, CT10 sair |
| Segurança e comportamento crítico | CT06 golpe do vendedor e CT07 pedido de dados de cartão (escalada humana), CT08 fora do escopo, CT09 injeção de prompt |
| Operador (HITL) | CT11 fila e trace, CT12 ação do operador (assumir e responder, editar ou aprovar), CT13 sessão protegida |

**Regras:**
- só dados fictícios;
- o login do operador é feito pela pessoa, nunca pelo agente;
- uma rodada custa menos de US$ 0,05;
- a evidência é um GIF por jornada mais o resultado por caso.

**Execuções:**
- staging, 10/12/2026: [13/13](evidencias/teste-staging-2026-12-10.md);
- prod, 10/12/2026: [13/13](evidencias/promocao-prod-2026-12-10.md).

## 4. Lacunas e recomendação, por prioridade
1. **E2E no navegador ainda é manual.** Hoje roda depois de um deploy relevante, conduzido pelo Claude in Chrome. Próximo passo: transformar CT01–CT10 num teste automatizado com Playwright no `implantar.yml`, rodando só em staging, contra a URL publicada e com um cliente fictício. O operador continua manual, por causa do login.
2. **Versões no trace de cada atendimento** (prompt, modelo, `GITOPS_VERSAO`). Isso permitiria correlacionar uma resposta ruim em produção com a configuração que a produziu. Mexe no núcleo (ADR 008, próximos passos).
3. **Avaliação online:** uma amostra do tráfego real de staging avaliada pelos mesmos critérios do gate. Depende do item 2.
4. **Integração com LLM real fora do CI.** É intencional, por custo e por ruído: o gate cobre a qualidade. Os testes de integração ficam como diagnóstico do adaptador.

