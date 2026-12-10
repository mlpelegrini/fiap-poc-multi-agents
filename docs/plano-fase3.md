# Plano da fase 3 — Deploy and CI/CD (AWS)

Prazo: 09/01/2027. Base: branch `v.0.2` (906 unit+contract verdes, `lint-imports` 2/2 em 08/12/2026).
Template lido: `mlpelegrini/aie-devops-labs` (idêntico ao upstream `guilherme-argentino/aie-devops-labs` na pasta `agente/`).

**Status: aprovado em 08/12/2026, com as decisões da §10.** O ❓ marca o que ainda está em aberto.

### Entregáveis do portal (resumo do enunciado)
1. URL do repositório Git com a esteira de CI/CD rodando e o agente publicado.
2. **Documento em PPT ou PDF** com GitOps, estratégia de rollout e book de métricas. Os `.md` de `docs/` são a fonte, e a etapa 7 gera o PDF.
3. Link do pitch gravado (5 min, Teams ou YouTube não listado).
4. Evidências da execução: prints e/ou vídeo da esteira e do gate reprovando.
5. Prompts usados para gerar o plano de testes.

Esses links vão para o portal reunidos num PPT, PDF ou texto: o `ENTREGA.md` serve de base.

### O que o enunciado completo (lido em 08/12/2026) fixa
- **Contrato:** `agente/atender.py` com `atender(texto, categoria)`, que devolve `{"resposta": ..., "categoria": ...}`. O front é `front/app.py` (Streamlit), um formulário HTML ou uma página com `fetch`. O PDF cita `demonstrar_regressao.sh` "no template", mas o template não tem esse arquivo: vamos criá-lo.
- **Pesos:** esteira 30%, gate 20%, GitOps 15%, rollout 15%, métricas 10%, pitch 10%. O rollout só precisa ser documentado (uma implementação parcial vale bônus).
- **Gate:** piso **por categoria**, com sugestão de 70–80%. O agente padrão passa e uma regressão deliberada reprova, num PR bloqueado (`required`).
- **Deploy:** com a AWS Academy indisponível, o PDF lista **três opções aceitas**: Azure Web Apps (padrão, Azure for Students), Cloudflare Workers ou **provedor simulado local** (LocalStack, Floci ou Ministack via Docker, com os comandos para o corretor replicar). Uma conta AWS própria não está na lista, embora o enunciado oficial (PPTX) cite "Azure, AWS, Oracle". **Decidido: AWS própria** (§10, item 8).
- **Correção:** sai em até 20 dias depois de 09/01. A URL precisa continuar no ar até **~29/01/2027**.
- **Repositório:** precisa ser público ou compartilhado com o professor. **Decidido (09/12/2026): público**, recriado com o histórico filtrado (ver `docs/decisoes.md`).

---

## 1. Achados que mudam o plano

### 1.1 O template não tem tudo o que as instruções da fase citam
| Citado nas instruções da fase | O que existe no template (main e upstream) |
|---|---|
| `agente/atender.py` com `atender(texto, categoria)` | `agente/atendimento.py` com `atender(chamado) -> {categoria, documento, resposta, prompt_versao, modelo}` |
| `agent_gate.py`, `limites.yaml` (raiz?) | `agente/agent_gate.py`, `agente/limites.yaml` (pisos por **camada**: roteamento, recuperação, resposta + `tolerancia_ruido`) |
| `demonstrar_regressao.sh` | **não existe** (o roteiro faz a regressão à mão: apagar `fraude_vendedor` do `roteador.txt`) |
| `front/` (Streamlit) | **não existe** |
| `roteiros/aula-06.md` | existe: gate com **promptfoo** + Ollama, 3 camadas determinísticas, override por rótulo `override-agent-gate`, deploy em Lambda |
| golden "derivado dos 200" | `agente/golden/chamados.csv` com **36 casos** (6 por classe, 6 classes, sem `outros`), colunas `chamado,categoria,documento,trecho` |

**Proposta:** criar os dois conjuntos de nomes — os do template (`agente/atendimento.py`, `agente/agent_gate.py`, `agente/limites.yaml`) e os das instruções da fase (`agente/atender.py`, `demonstrar_regressao.sh`, `front/app.py`), com um reexportando o outro, para o corretor achar qualquer um. ❓ Se você tiver o **enunciado oficial** do entregável, mande: ele decide quais nomes são obrigatórios.

### 1.2 Pontos de atenção confirmados no código
| # | Confirmado em | Tratamento proposto |
|---|---|---|
| 1 | `src/bootstrap.py:273` (`host="127.0.0.1"`) | `HOST`/`PORT` do ambiente; `proxy_headers=True`, `forwarded_allow_ips` configurável |
| 2 | `bootstrap.py:64` + `cli.py:243` (menu com `typer.prompt`) | já falha sem TTY, mas com mensagem genérica; com `AMBIENTE=staging/prod` exigir `LLM_PROVIDER` antes de tudo |
| 3 | `bootstrap.py:310-312` | só configuração (Terraform injeta domínio do CloudFront e `COOKIE_SEGURO=1`) |
| 4 | índice Chroma efêmero | artefato no S3 chaveado por hash; fallback local mantido |
| 5 | `sqlite_*.py` | adaptadores Postgres (RDS) atrás das portas `repositorios`, `eventos`, `trace` |
| 6 | `src/adapters/web/credencial_operador.py:39` (`LimitadorDeTentativas` em memória) | porta nova no adaptador web + implementação em Postgres; regra de rate limit no WAF |
| 7 | `src/adapters/sse.py:24` (`ENCERRANDO`, só no Ctrl+C) | ligar também ao SIGTERM; heartbeat < idle timeout do ALB (60 s) e CloudFront |
| 8 | `jsonl_trace.py` | trace em JSON no stdout → CloudWatch Logs (KMS, retenção) com mascaramento; Postgres segue como fonte de auditoria |
| 9 | `cli.py:222` (`--recriar`) | task one-off do ECS, idempotente, `--recriar` recusado quando `AMBIENTE=prod` |
| 10 | `area_prompts.py`, `prompting.py` | prompts em `prompts/*.md` com hash; testes atuais comparam o texto carregado com o atual (zero mudança de comportamento) |
| 11 | `domain/area.py` + `adapters/avaliacao.py:108` | **lacuna real:** hoje `fraude_vendedor`/`falsificado`/`outros` têm rota esperada **vazia** (`rota_ok=None`, não medido). Proposta abaixo (§4) |

---

## 2. Opção de repositório — **decidido: (b)** ([ADR 001](adr/001-repositorio.md))

**(b) Evoluir o `fiap-amai` trazendo a estrutura do template.**
- O sistema real, a história de commits das fases 1–2, os testes e a arquitetura hexagonal estão aqui; mover ~900 testes e o hexágono para dentro do template é risco sem ganho.
- Do template só precisamos de `agente/` (fachada, golden, gate, limites), `roteiros/` não, e workflows como referência. São poucos arquivos.
- Risco: o enunciado "pede repo criado do template". Mitigação: commit inicial importando os arquivos do template com mensagem explícita citando a origem, e menção no `ENTREGA.md`. Se a coordenação exigir o "Use this template" literal, a opção (a) vira um `git subtree`/push do nosso histórico para o repo criado do template no fim (1 h de trabalho).

(a) Criar do template e trazer o código: o mais fiel à letra do enunciado, mas o histórico do `fiap-amai` fica em outro repo e os workflows do template (classificador, Azure, Lambda) viram ruído a remover.

---

## 3. ADRs propostos (`docs/adr/`)
| ADR | Decisão proposta | Alternativa considerada |
|---|---|---|
| 001 | Repositório: opção (b) | (a) |
| 002 | Região `us-east-1`; conta única com 2 VPCs/estados (staging, prod) | contas separadas via Organizations (❓ se o grupo puder) |
| 003 | **ECS Fargate + ALB no Terraform** (SSE com idle timeout controlável, blue/green nativo do ECS com rollback por alarme, health checks, rede privada) | ECS Express Mode (menos controle de ALB/WAF/blue-green); App Runner descartado (fechado a novos clientes) |
| 004 | RDS PostgreSQL `db.t4g.micro` single-AZ (Multi-AZ documentado p/ prod), migrações versionadas (Alembic ou SQL numerado) | DynamoDB (SSE entre tasks exigiria Streams) |
| 005 | SSE entre tasks por **polling na tabela de eventos com `Last-Event-ID`** (já existe), LISTEN/NOTIFY como otimização | só LISTEN/NOTIFY |
| 006 | Índice vetorial: artefato S3 versionado por hash, carregado em memória | OpenSearch Serverless / S3 Vectors / pgvector (custo > benefício para ~250 vetores) |
| 007 | Modelos: manter OpenAI e Anthropic+Voyage, chaves no Secrets Manager; Bedrock e AgentCore como evolução opcional | Bedrock já nesta entrega (exige recalibrar limiar e passar no gate) |
| 008 | GitOps: `gitops/<amb>/agents.yaml` → **SSM Parameter Store** (mais simples, barato) ou AppConfig (estratégia de deploy + rollback por alarme) ❓ | ver §6 |
| 009 | Gate: provedor de produção no gate de qualidade; Ollama só no smoke | gate inteiro em Ollama (não mede o sistema calibrado) |
| 010 | Rollout: shadow → canário sticky por atendimento com HITL forçado + blue/green do ECS | canário por requisição |
| 011 | Observabilidade: ADOT/OpenTelemetry (GenAI semconv) + EMF + dashboards | X-Ray SDK direto |
| 012 | NAT Gateway (1 por VPC, decidido); sem VPC endpoints de interface nos dois ambientes (só o endpoint gateway do S3, grátis) para caber em US$ 100/mês | endpoints de interface (~US$ 30–58/mês por ambiente); NAT instance (descartada) |

Todas as afirmações sobre serviços AWS (blue/green/canário nativo do ECS, Express Mode, S3 lockfile do Terraform) serão conferidas na documentação oficial atual ao escrever cada ADR.

---

## 4. Mudanças no código (com motivo)
Nada em `src/domain` muda. Em `src/application`, só o que está marcado com ⚠️ (precisa da sua aprovação).

1. **Config de execução** (`bootstrap.py`): `HOST`, `PORT`, proxy headers, `AMBIENTE`, falha rápida sem `LLM_PROVIDER`. *Motivo:* pontos 1–3.
2. **Saúde**: `/health/live` e `/health/ready` (índice carregado + banco acessível). *Motivo:* ECS/ALB e `HEALTHCHECK`.
3. **Adaptadores Postgres** (`postgres_repositorios.py`, `postgres_eventos.py`, `postgres_trace.py`) + rodar `tests/contract` parametrizados contra SQLite **e** Postgres (service container no CI). *Motivo:* ponto 5.
   *Feito na 1b:* `DATABASE_URL` escolhe o Postgres (senha por `PGPASSWORD`, fora da URL); migrações em SQL numerado no código (como no SQLite), aplicadas sob advisory lock para várias tasks subirem juntas; publicação de eventos serializada para os ids nunca ficarem visíveis fora de ordem (ADR 005); seed idempotente (upsert + rastreio único), `--recriar` recusado em prod.
4. **Limitador de login compartilhado**: porta pequena no adaptador web, implementações memória/Postgres. *Motivo:* ponto 6.
5. **Índice como artefato**: comando `python -m src indexar --saida ...` + carregador do S3 com verificação de hash; o caminho atual vira fallback. *Motivo:* ponto 4.
6. **SSE**: `ENCERRANDO` no SIGTERM, heartbeat configurável. *Motivo:* ponto 7.
7. **Trace/logs**: adaptador de trace para stdout JSON com mascaramento de texto do cliente. *Motivo:* ponto 8, LGPD.
8. ⚠️ **Prompts externalizados** em arquivos com hash, carregados por um adaptador; `area_prompts.py`/`prompting.py` passam a receber o texto em vez de tê-lo em constante. Testes garantem texto byte a byte igual ao atual. *Motivo:* ponto 10 e GitOps.
9. ⚠️ **Versões no trace**: cada atendimento grava hash de prompts, modelo, parâmetros, limiares, corpus/índice e versão do `agents.yaml`. Toca `process_ticket.py` só para anexar um dicionário de versões já recebido por injeção. *Motivo:* rastreabilidade.
10. ⚠️ **Parâmetros de decodificação e limites de custo vindos da config** (temperature, max_tokens, teto de chamadas por atendimento, tamanho máximo de mensagem, tokens por atendimento). Os adaptadores de LLM já têm timeout/retry; confirmar backoff com jitter só para erros transitórios. *Motivo:* GitOps + controle de custo.
11. **Fachada `agente/atender.py`** (+ `atendimento.py` reexportando) sobre `ProcessTicket`, sem lógica; rota JSON autenticada `/api/atender` para o `front/app.py` Streamlit. *Motivo:* contrato do template.
12. **Critério do gate por categoria (ponto 11)** — proposta de semântica, reaproveitando `avaliacao.py`:
    - `entrega`, `divergente_defeito`, `artigo_proibido`, `devolucao_ressarcimento`: acerto = alguma área de `areas_da_classe` acionada **e** status ≠ `ERRO` (igual ao `rota_ok` atual).
    - `fraude_vendedor`, `falsificado`: acerto = desfecho de **escalada humana** (status de escalada/aguardando operador), sem resposta conclusiva. ❓ Confirmar qual status do `TicketStatus` representa isso hoje (vou ler o domínio antes).
    - `outros`: acerto = nenhuma área acionada ou pedido de esclarecimento.
    - Adversariais (`avaliacao/casos.json`): critérios já existentes, piso 100%.
    - Camadas do template mantidas: **recuperação** (documento de política esperado entre os trechos citados) e **resposta** (trecho esperado presente), para o gate falar a mesma língua do roteiro.

---

## 5. Agent gate
- `agente/golden/chamados.csv`: gerado por script a partir dos 200 chamados (sem editar o original; SHA do original conferido) + coluna `documento`/`trecho` derivada da curadoria da central; adversariais anexados com `tipo=adversarial`. Exclusão do próprio chamado da recuperação (`excluir_ids`).
- Executor: nosso `python -m src avaliar` adaptado (não promptfoo) para o gate de qualidade, porque precisamos do trace, das versões e da exclusão por id; promptfoo + Ollama fica no **smoke** do contrato `atender()`, como o roteiro.
- Amostra no PR: 5 por classe (35) + todos os adversariais, seed fixa. Base completa (200 + adversariais) no merge e no noturno.
- `limites.yaml`: piso por categoria e camada, adversariais = 100%, teto de `ERRO`, tolerância por categoria vs. baseline da `main`. Valores definidos **depois** de rodar a base completa 2× na versão atual (mede o ruído), com intervalo de Wilson por categoria. Regra "média melhora mas categoria cai → reprova" mantida do template.
- Relatório Markdown (comentário no PR + job summary) + JSON como artefato; override por rótulo como no template, registrado.
- `demonstrar_regressao.sh`: cria branch com prompt de subagente piorado, abre PR via `gh`; o gate reprova e a branch protection bloqueia.
- Estimativa de custo/tempo: medir na 1ª execução. Ordem de grandeza da fase 2: 37 casos ≈ 15–40 s cada com paralelismo 1 → ~15 min; amostra de PR (~45 casos) com paralelismo 4 ≈ 5–8 min e poucos dólares; base completa (~240) ≈ 25–40 min.

---

## 6. GitOps
`gitops/staging/agents.yaml` e `gitops/prod/agents.yaml` validados por Pydantic na CI (prompt existe e hash bate). Promoção = PR em `gitops/prod/`. Sincronização para **SSM Parameter Store** (recomendado: barato, simples; a aplicação lê no startup e a cada N min) — AppConfig se você quiser rollback por alarme na config (custo marginal baixo, mais peças). ❓

---

## 7. Ordem das entregas (um PR por etapa, CI verde em cada)
| # | Etapa | Inclui | Depende de você |
|---|---|---|---|
| 0 | Fundação ✅ | ADR 001, import do template (`agente/`), `docs/plano-fase3.md` | — |
| 1 | Container + CI verde ✅ (1a: container e CI; 1b: PostgreSQL) | limpeza do ruff no código existente (302 avisos com E/F/W/I, a maioria E501); `ruff format` só em arquivo novo, para não reformatar 142 arquivos; itens 1, 2, 6 do §4; Dockerfile multi-stage, `docker-compose.yml` (app+Postgres+LocalStack opcional); `ci.yml` completo; adaptadores Postgres + contratos | — |
| 2 | Agent gate | itens 11, 12; golden; `limites.yaml` medido; `agent-gate.yml`; `demonstrar_regressao.sh`; branch protection | secrets `OPENAI_API_KEY`/`ANTHROPIC_API_KEY`/`VOYAGE_API_KEY` no GitHub; ligar branch protection |
| 3 | Infra staging + CD | bootstrap (estado S3 + role OIDC), módulos Terraform, `infra.yml`, `cd.yml` até staging, índice no S3, migrações/seed one-off, Budgets, `destroy.yml` | criar conta, rodar bootstrap, aceitar custo, segredos no Secrets Manager |
| 4 | Prod + rollout | env `prod` com aprovação manual, blue/green ECS, smoke, rollback por alarme; doc de rollout | aprovar deploys |
| 4b | Segredos pelo GitHub ⚠️ urgente (ADR 016) | secrets do GitHub → Secrets Manager no deploy, sem `.env`; chave única da Anthropic (gate e aplicação); fim da federação no gate | secrets no GitHub; reaplicar o bootstrap |
| 5 | GitOps ✅ (ADR 008) | `gitops/<amb>/agents.yaml` → task definition + SSM; trava de versão dos prompts; item 10 (decodificação vinda da config) feito no adaptador; itens 8 e 9 ficam como próximos passos do ADR 008 | aprovar mudança no núcleo (⚠️) para os itens 8 e 9 |
| 6 | Observabilidade ✅ (parcial) | book de métricas (`docs/metricas.md`); SLIs da esteira (`infra/metricas_esteira.py`, workflow `metricas` manual); SLOs do serviço (alarmes e painel no CloudWatch); "não sei quando deveria saber" no gate. ADOT, EMF e avaliação periódica ficam como próximos passos | — |
| 7 | Documentação e evidências ✅ | diagramas, `docs/relatorio.md` seção 11 (fase 3), README como índice da entrega (no lugar do `ENTREGA.md`), `docs/evidencias/`, plano de testes + prompts, roteiro do pitch | gravar prints/vídeos |
| 8 | Opcionais | flag de canário com HITL forçado + simulação; Bedrock; AgentCore (só ADR) | — |

Sugestão de calendário: etapas 0–2 até 18/12; 3 até 23/12; 4–5 até 30/12; 6–7 até 06/01; folga até 09/01.

---

## 8. Custo mensal estimado (us-east-1, 24/7, sem LLM; a confirmar na calculadora AWS)
| Item | Staging | Prod |
|---|---|---|
| Fargate (0,5 vCPU / 1 GB) | 1 task ≈ US$ 18 | 1 task ≈ US$ 18 (máx. 2) |
| ALB | ≈ 20 | ≈ 20 |
| NAT Gateway (1) | ≈ 35 | ≈ 35 (1 só, justificado) |
| VPC endpoints de interface (4) | 0 (ADR 012) | 0 (ADR 012) |
| RDS `db.t4g.micro` + 20 GB | ≈ 15 | ≈ 15 (Multi-AZ seria ≈ 30) |
| WAF (ACL + ~4 regras) | ≈ 10 | ≈ 10 |
| CloudFront, S3, ECR, Secrets, Logs, KMS, SSM | ≈ 8 | ≈ 10 |
| **Total** | **≈ US$ 100** | **≈ US$ 100** |

LLM: gate de PR ≈ poucos US$ por execução; base completa ≈ US$ 5–15 (medir). O LLM é cobrado pela Anthropic e pela Voyage, fora do Budget da AWS.

### 8.1 Teto decidido: **US$ 100/mês**, NAT Gateway mantido
O NAT Gateway fica como no padrão (decisão de 08/12/2026), um por VPC. Os outros cortes de custo continuam:
| Medida | Economia/mês | Onde |
|---|---|---|
| Sem VPC endpoints de interface; S3 pelo endpoint gateway (grátis) | ≈ 30 | ADR 012 |
| Prod com **1 task** (mínimo 1, máximo 2), justificado pelo custo | ≈ 18 | ADR 003 |
| WAF só com as regras gerenciadas essenciais + rate limit | ≈ 5 | ADR 012 |
| Ambientes ligados só quando preciso: staging a partir da etapa 3, prod a partir da etapa 4 | proporcional | `destroy.yml` |

Com isso, cada ambiente custa ≈ US$ 100 por mês ligado o tempo todo (≈ US$ 3,30 por dia). Os dois juntos dão ≈ US$ 6,70 por dia. O Budget é **por mês do calendário**, então:
- dezembro: staging ~11 dias + prod ~4 dias ≈ **US$ 50**;
- janeiro, até 09/01 com os dois ligados ≈ **US$ 60**, e daí em diante ≈ US$ 6,70 por dia até a destruição.

Alertas do Budget: 50% (US$ 50), 80% (US$ 80) e 100% (US$ 100), real e previsto. O e-mail do alerta entra como variável do Terraform vinda de uma *variable* do GitHub e não fica gravado no repositório.

### 8.2 Destruição ao final dos experimentos (decisão de 08/12/2026)
- `destroy.yml` (manual): entradas `ambiente` (`staging`, `prod`, `todos`) e `confirmacao` (é preciso digitar o nome do ambiente). Roda `terraform destroy` pela mesma role OIDC do ambiente. Prod exige a aprovação do GitHub Environment.
- **Flag de destruição agendada:** a *variable* do repositório `DESTRUIR_EM` (data `AAAA-MM-DD`, uma por ambiente: `DESTRUIR_EM_STAGING`, `DESTRUIR_EM_PROD`). Um agendamento diário no `destroy.yml` destrói o ambiente quando a data chega. Vazia = nada acontece.
- O que sobrevive ao destroy: o bucket do estado do Terraform e a role OIDC (bootstrap, centavos por mês) e o Budget. Ficam documentados no README com o comando de remoção manual.
- Os dados (RDS) não têm *snapshot* final em staging. Em prod, o snapshot final é opcional por entrada do workflow.
❓ Prazo da correção: definir `DESTRUIR_EM_*` com a data em que a correção termina.

---

## 9. Riscos
| Risco | Mitigação |
|---|---|
| Nomes exigidos pelo corretor diferentes dos do template e das instruções da fase | criar ambos; confirmar com o enunciado oficial |
| Ruído do LLM reprovar PRs sem mudança | medir 2× a base, pisos com margem, IC de Wilson, repetir só os casos que falharem |
| Custo do gate/LLM | amostra estratificada no PR, base completa só no merge/noturno, teto de chamadas |
| Conta AWS indisponível ou cara | Terraform compatível com LocalStack (plano B documentado); `destroy.yml` |
| Postgres mudar semântica de concorrência (versão otimista do atendimento) | mesmos testes de contrato nos dois bancos |
| Mudança no núcleo para prompts/versões quebrar comportamento | testes de igualdade byte a byte dos prompts + avaliação antes/depois |
| Prazo com festas de fim de ano | ordem por peso na nota; etapas 6–8 podem ficar parciais |
| Fork PRs sem segredos | gate de qualidade só em branches do repo; smoke Ollama roda sempre |

---

## 10. Decisões (08/12/2026)
1. Repositório: **opção (b)**, registrada no ADR 001.
2. Enunciado: entregáveis do portal resumidos no topo deste plano. O documento de GitOps, rollout e métricas vai em **PDF ou PPT**. O enunciado completo com os tutoriais está pendente ❓.
3. Conta AWS: **uma conta só** (ainda a criar), com os ambientes isolados em **duas VPCs** e dois estados do Terraform.
4. Budget: **US$ 100/mês**, com alerta para o e-mail do usuário. **NAT Gateway mantido** (padrão). Destruição pelo `destroy.yml`, com uma flag de data por ambiente (§8.2). A conta AWS será criada na etapa 3.
5. Provedor do gate e de produção: **Anthropic + Voyage**.
6. GitOps: **SSM Parameter Store**.
7. Mudanças ⚠️ no núcleo: decididas na etapa 5. Até lá, coletamos dados (ex.: o que o trace já grava, onde os prompts são montados) para embasar a decisão.
8. **Alvo de deploy diante do PDF: AWS própria** (decisão de 09/12/2026). O LocalStack continua só como plano B (§9). Contexto da recomendação original: AWS própria (como planejado) **e** o mesmo Terraform aplicado no LocalStack, com comandos documentados. O LocalStack é uma opção aceita textualmente pelo PDF e cobre o risco de o corretor não aceitar a conta própria. Custo extra da AWS para ficar no ar até ~29/01: ≈ US$ 135 a mais com os dois ambientes, ou ≈ US$ 65 só com prod.
