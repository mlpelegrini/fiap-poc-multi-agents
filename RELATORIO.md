# Relatório — Sistema multiagente com RAG para tickets de e-commerce

## 1. Estado de validação (leia primeiro)

Atualizado ao fim da fase 2 (2026-11-03). Provedor exercitado: **Anthropic (`claude-haiku-5-5`) + Voyage
(`voyage-code-4`)**. O caminho **OpenAI nunca foi exercitado com chave real** (os testes dele ficam pulados).

| O que | Estado |
|---|---|
| Suíte sem chave (unit 672 + contract 101 + integration 27) | **763 passam, 37 pulados com aviso** |
| Fases 1 e 2 com LLM e embeddings reais (`tests/integration` + `tests/contract`) | **121 passam, 1 falha, 6 pulados** (OpenAI). A falha: `test_chamados_reais_leave_one_out[90]` (R00085), o compositor copiou um trecho cru de caso anterior e a verificação de vazamento reprovou. É a pendência "vazamentos do compositor" abaixo; **não foi corrigida** |
| Regra hexagonal (`lint-imports`, 2 contratos) + `tests/unit/test_architecture.py` | **Passam** |
| `data/chamados-200.csv` | **Inalterado** (SHA-256 conferido em `tests/csv.sha256`) |
| Avaliação ponta a ponta da fase 1 (`avaliacao/resultados/avaliacao.md`, 37 casos) | Executada com LLM real: rota correta 12/12 nas classes com tool, **7 casos reprovados, todos por status `ERRO`** (validação estrita ou vazamento detectado), 13 `ESCALADO_HUMANO`, 15 `AGUARDANDO_CLIENTE`, 2 `IMPOSSIVEL` |
| Verificação final da fase 2 no navegador real | Seção 9.8 |
| Calibração do limiar de recuperação fraca | **Pendente** (0,35 provisório) |

O que continua **não demonstrado**: qualidade das respostas em escala (a avaliação mede critérios estruturais,
não acerto de conteúdo), resistência a injeção com modelos reais além dos casos adversariais da avaliação e o
caminho OpenAI.

## 2. Achados sobre a base e o material de apoio

- `data/chamados-200.csv`: 200 chamados, separador `;`, UTF-8, sem campos vazios, sem duplicatas.
  Colunas de produto, vendedor, cliente, datas, texto livre (126–1064 caracteres, média 321),
  `categoria_informada_cliente`, `tags_sistema` e `classe`.
- `classe` tem **7 valores** (30 cada de artigo_proibido, falsificado, devolucao_ressarcimento, entrega,
  fraude_vendedor, divergente_defeito; 20 de outros), mas o fluxo exige **5 tools**. `divergente_defeito`
  cobre duas tools; **falsificado, fraude_vendedor e outros (80 de 200 = 40%) não têm tool**.
- `categoria_informada_cliente` difere de `classe` em **67 de 200 (33%)**: sinal ruidoso, usado como fonte de
  conflito "ticket × base".
- **A base não tem coluna de resolução nem política.** Não existem "resoluções de chamados passados" para
  usar como evidência. O RAG recupera casos anteriores (o que clientes relataram e a classe em que caíram),
  que mostram *padrões*, não decisões da empresa.
- `Aula_07/` (o prompt a chama de `Aula_7/`) é um planejador de workshops (LangGraph, memória SQLite,
  MCP/A2A, HITL). Li o `README.md`, o `lesson.py` e as quatro regras `dados/regras/D1–D4.md` (locação de
  espaço, alimentação, materiais e instrutor); examinei a estrutura do `workflow.py` e busquei por termos de
  e-commerce nos demais arquivos (`memory.py`, `integrations.py`, `app.py`, front-end) sem encontrar nada.
  **Nada ali se aplica ao domínio de chamados**: as regras D1–D4 não foram indexadas. A aula serviu de
  referência de padrões (RAG pequeno, tratar documento como dado, pausa humana).

## 3. Conceito da arquitetura

Arquitetura hexagonal (ports & adapters): o núcleo decide sem saber qual LLM, vector store ou interface existe.

```
                      ┌───────────────────────── adapters/ (entrada) ─────────────┐
                      │ CLI (Typer + Rich)                                         │
                      └──────────────┬─────────────────────────────────────────────┘
                                     │ TicketHandlerPort
┌────────────────────────────────────▼─────────────────────────────────────────────────┐
│ application/   ProcessTicket ─ Classifier ─ AreaAgent×5 ─ Composer                   │
│        usa só ports + domain          │ LLMPort · RetrieverPort · TracePort          │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ domain/  Ticket · Area · RoutingDecision · Evidence · Gap · Parecer · TicketStatus   │
│          TicketState (proposed_status, finalize) · RespostaUsuario · coerência       │
└──────────────────────────────────────────────────────────────────────────────────────┘
        ▲ implementados por adapters/ (saída): OpenAILLM · AnthropicLLM · ChromaHybridRetriever
          OpenAIEmbedding/VoyageEmbedding · CsvKnowledgeSource · JsonlTrace          bootstrap.py = único wiring
```

Dependências apontam para dentro; é verificado por teste (`tests/unit/test_architecture.py`) **e** por
`lint-imports`. O function calling real acontece em `adapters/llm_*.py`; o `tool_use` devolvido vira
`RoutingDecision` no domínio, e o trace registra o `tool_use` original.

### Caminhos possíveis

```mermaid
flowchart TD
    A[Chamado] --> B{Classificador LLM<br/>function calling}
    B -- falha / tool inválida --> E1[ERRO: registrado + explicado]
    B -- nenhuma tool --> S[Sem rota: o modelo pede esclarecimento]
    S --> S1[Compositor escolhe entre<br/>AGUARDANDO_CLIENTE · IMPOSSIVEL · ESCALADO_HUMANO]
    B -- 1..n tools --> C[Subagente por área + RAG]
    C -- falha RAG/LLM/saída inválida/parecer incoerente --> P[Parecer ERRO com Gap erro]
    C --> D[Parecer: status + fontes citadas + lacunas]
    D --> F[Status = pior caso entre áreas<br/>escalada pedida → ESCALADO_HUMANO<br/>baixa confiança → nunca RESOLVIDO]
    P --> F
    F --> G[Compositor]
    G -- inválido / vazamento / falha --> E2[Mensagem estática honesta + status ERRO]
    G --> H[Resposta: SOLUÇÃO · INSTRUÇÕES · IMPOSSIBILIDADE]
    S1 --> H
    E1 --> G
```

| Caminho | Status final | Desfecho ao usuário |
|---|---|---|
| Parecer fundamentado, sem lacuna bloqueante | `RESOLVIDO` | (a) solução |
| Faltam dados/documentos do cliente | `AGUARDANDO_CLIENTE` | (b) instruções do que enviar/fazer |
| Não é possível seguir | `IMPOSSIVEL` | (c) razão + próximo passo |
| Modelo pediu escalada ou caso exige humano | `ESCALADO_HUMANO` | (c) |
| Classificação com baixa confiança | no máximo `AGUARDANDO_CLIENTE` | (b), com aviso da incerteza |
| Sem rota | `AGUARDANDO_CLIENTE` / `IMPOSSIVEL` / `ESCALADO_HUMANO` | (b) ou (c) |
| Qualquer falha técnica | `ERRO` | (c) |

Multiárea: um subagente por área acionada; o **pior** status vence (precedência
`ERRO > ESCALADO_HUMANO > IMPOSSIVEL > AGUARDANDO_CLIENTE > RESOLVIDO`).

### Fallbacks (nada é suprimido em silêncio)

| Situação | O que acontece |
|---|---|
| Classificador devolve tool inexistente/argumento inválido/área repetida/nada | `ClassificationError` → `ERRO`; o trace guarda o `tool_use` original que causou a falha |
| Nenhuma tool chamada | Tratado como esclarecimento/escalada, com o texto do próprio modelo; **nunca rota padrão** |
| RAG indisponível, LLM falha, saída fora do contrato, fonte citada inexistente | Parecer `ERRO` com `Gap(erro)` descrevendo a causa; as lacunas já detectadas são preservadas |
| Parecer incoerente (RESOLVIDO com lacuna bloqueante; AGUARDANDO_CLIENTE sem ação) | Vira `ERRO` com a incoerência registrada; **não é "corrigido" em silêncio** |
| Recuperação ausente/fraca, conflito ticket × base ou entre trechos | Lacuna detectada **pelo código** (não pelo LLM), entregue ao modelo e exposta ao usuário |
| Compositor inválido (sem aviso por tipo de lacuna, vazamento de id/trecho/jargão, status alterado) | `ComposerError` → `ERRO` |
| Compositor falha | Única mensagem estática do sistema: diz que houve falha e qual o próximo passo; não afirma nada sobre o chamado |
| Trace não pode ser gravado | `TraceError` propaga (auditoria é requisito) |

## 4. Decisões

Para cada decisão: escolhido · por quê · alternativas consideradas e por que foram descartadas.

| Decisão | Escolhido | Por quê | Alternativas descartadas |
|---|---|---|---|
| **Hexagonal vs pipeline simples** | Hexagonal com 6 portas | Núcleo testável sem rede (366 testes sem chave); troca de provedor sem tocar no domínio (2 adaptadores de LLM); fronteiras verificáveis por lint | *Script/pipeline único*: menos código, mas testes exigiriam mocks acoplados ao SDK e as fronteiras não seriam verificáveis. Custo assumido: mais arquivos e indireção (~1,8 mil linhas em `src/`) |
| **Framework vs código próprio** | Código próprio sobre os SDKs | O critério exige function calling real e `tool_use` original no trace; o fluxo é linear (classificar → áreas → compor) | *LangChain/LangGraph* (usados na Aula_07): bons para pausas e checkpoints, que aqui não são necessários; escondem o `tool_use`. Custo: dois adaptadores de provedor escritos à mão |
| **Vector store e recuperação** | Chroma embutido (cosseno) + BM25 (`rank_bm25`), fusão por RRF; `score` reportado = cosseno | Lexical acha nomes de produto e termos exatos; denso acha paráfrases. RRF só ordena (depende de posições), então o limiar usa o cosseno, que é absoluto | *FAISS* (sem filtros/metadados nativos; usamos exclusão de id e filtro por classe); *TF-IDF puro* (Aula_07; sem semântica); *só embeddings* (perde correspondência lexical); bancos externos (infra desnecessária para 200 registros) |
| **Chunking** | 1 chunk por chamado; conteúdo = produto + categoria + texto; a `classe` fica **fora** do texto indexado | Textos curtos (média 321 caracteres): dividir quebra o contexto sem ganho. Rótulo no texto contaminaria o embedding e vazaria a resposta | *Janelas/sentenças*; *incluir classe no texto* |
| **Single vs multi-roteamento** | Multi: o modelo pode chamar várias tools; pior caso vence | Chamados reais misturam áreas (ex.: atraso + defeito); forçar uma escolha esconderia a multiplicidade, o que o enunciado proíbe | *Roteamento único*. Custo: mais chamadas ao LLM; um `ERRO` em qualquer área derruba o consolidado; subagentes rodam em sequência (trace determinístico), paralelizar é melhoria futura |
| **Taxonomia (7 classes × 5 tools)** | Manter só as 5 tools; falsificado/fraude/outros caem em "área mais próxima com baixa confiança", "sem rota" ou escalada | Decisão tomada com o usuário; honesta sobre a lacuna; sem tool artificial | *6ª tool `escalar_humano`* (foge das 5 áreas); *mapear falsificado→divergente* (esconde a lacuna) |
| **Formato do trace** | JSONL, um arquivo por chamado, um evento por etapa, escrito e descarregado a cada evento | Legível, gravável de forma incremental (falha no meio ainda deixa rastro), fácil de inspecionar e comparar | *Log único* (mistura chamados); *SQLite* (consulta melhor, leitura/diff pior); *OpenTelemetry* (excessivo) |
| **Status** | `EM_ANALISE` (inicial) + 5 finais; `proposed_status()` é função pura do domínio; `finalize()` só aceita o status proposto | Impede status fixo ou inventado pelo LLM; o compositor só escolhe quando **não há rota**, entre 3 status | *Deixar o compositor decidir sempre* (status vira texto livre do modelo) |
| **Lacuna "base sem política"** | `Gap(incompleto)` fixo e **não bloqueante** em todo parecer | O plano previa `ausente`, mas isso bloquearia qualquer `RESOLVIDO`. É dita ao usuário | *`ausente`* (nunca haveria RESOLVIDO); *omitir* (esconderia a limitação) |
| **Validação estrita** | Saída inválida/incoerente → `ERRO` explícito, sem retry nem conserto | Evita contornar em silêncio. **Risco:** com modelo real pode gerar `ERRO` demais; só se mede com chave | *Retry/rebaixar para ESCALADO_HUMANO* (reescreve a decisão do modelo) |
| **Provedores de LLM** | Dois adaptadores de LLM (OpenAI, Anthropic) e dois de embeddings (OpenAI, Voyage AI, porque a Anthropic não tem API de embeddings). Provedor deduzido pela chave presente; com as duas, o usuário escolhe ao iniciar (ou `LLM_PROVIDER`). Modelos de LLM e de embeddings obrigatórios, sem padrão | Decisão do usuário; evita chutar identificador de modelo | *Um só provedor* |
| **Prompts** | Em código (`area_prompts.py`), um por área, com bloco "dados úteis" específico | A camada de aplicação não faz I/O de arquivo | *Arquivos `.md`* (plano original) |
| **Estratégia de testes** | Três camadas; fakes **só** em `tests/`; contrato = mesmo conjunto contra fake e adaptador real; integração pulada com aviso | Fake não diverge do real; nada de fake em produção; suíte roda sem chave | *`unittest.mock` por SDK* (acopla ao SDK); *gravar/reproduzir respostas* (sem chave para gravar); *só ponta a ponta* (custo e fragilidade) |
| **Opcionais** | Ver abaixo | Só o que agrega à resolução | — |

### Opcionais

| Opcional | Decisão | Justificativa |
|---|---|---|
| Memória | **Não** | Chamados são independentes e o enunciado exige isolamento; memória só adicionaria risco de vazamento |
| MCP / A2A | **Não** | Há uma única fonte local (CSV) e um único sistema; nenhum serviço externo a descobrir |
| Multimodal | **Não** | A base é só texto (nem há referência a imagens) |
| Human-in-the-loop | **Parcial** | O status `ESCALADO_HUMANO` e o aviso ao cliente existem; **não há interface de aprovação** (sem humano no escopo do trabalho) |
| Frontend | **CLI rica** (Typer + Rich) e **interface web local** (FastAPI + HTML puro, `python -m src servir`) | Dois adaptadores de entrada sobre a mesma porta, sem tocar no domínio. A web só escuta em localhost, sem autenticação, recusa Host/Origin não locais e nunca insere texto como HTML (tudo via `textContent`). Testada com cliente HTTP de teste e uma requisição real; **não foi aberta em um navegador pelos testes automatizados** |
| Políticas por área | **Parcial** | Cada subagente tem prompt próprio e orientação do que pedir ao cliente. **Não escrevi políticas de negócio**: seriam inventadas e contaminariam a avaliação |

## 5. Segurança e privacidade

- **Injeção:** ticket e trechos do RAG entram em blocos delimitados (`<ticket_data>`, `<casos_anteriores>`,
  `<contexto_do_atendimento>`); o system prompt os declara dados; o delimitador de conteúdo hostil é
  neutralizado; as saídas são validadas por schema. **Isto reduz o risco, não o elimina** — não foi medido contra
  um modelo real.
- **Mínimo de contexto:** cada agente recebe só uma projeção dos campos de que precisa (ex.: `tipo_cliente`
  só a área de devolução); o classificador não recebe a categoria informada (evita ancoragem); o compositor
  não recebe trechos crus nem ids de fonte.
- **Vazamento na resposta:** validação rejeita ids, nome do arquivo, 6 palavras seguidas copiadas de um caso e
  jargão interno (RAG, score, ferramenta…). É heurística: não garante ausência total.
- **Isolamento:** um `TicketState` novo por chamado; nenhuma memória entre chamados.
- **Segredos:** `.env` ignorado; chaves em `SecretStr`; teste confirma que não vão ao trace.
- **Nomes de arquivo do trace:** o id do chamado vem do usuário e é saneado (sem `..`, `/`, nomes reservados do Windows).
- **Privacidade:** o trace guarda texto do chamado, dados do cliente e a resposta, em disco, **sem política de
  retenção ou anonimização**. Para uso real isso precisaria ser tratado.

## 6. Verificação realizada

| Item | Resultado |
|---|---|
| Suíte (sem chave) | Ao fim da fase 1: 366 passam, 24 pulados. Hoje (fases 1+2): ver seção 1 |
| Recuperação em *leave-one-out* na base real, com embedding **de hash de tokens** (não semântico) + BM25 | classe do 1º resultado correta em **83,5%**; classe majoritária entre 5 em **78%** |
| Piores classes nesse baseline | `outros` 8/20; `divergente_defeito` 18/30 |
| Scores máximos de consultas da própria base (embedding de hash) | decis entre ≈0,55 e ≈0,76; uma consulta fora de domínio chegou a 0,50 por palavras comuns |

O baseline mede só a parte lexical e um embedding sintético; **não** representa o sistema com embeddings
reais. Os limites do teste (0,75 e 0,70) são margens de regressão sobre esse baseline, não metas.
O próprio registro é sempre excluído da busca (`excluir_ids`), e um teste falha se ele vazar.

### Como completar a verificação (itens ainda pendentes: 3 e o caminho OpenAI)

1. Preencher `.env` (chaves e modelos do provedor; ver `.env.example`).
2. `pytest tests/contract tests/integration` — roda os 21 testes hoje pulados.
3. Calibrar `recuperacao_minima` em `src/domain/policy.py` com embeddings reais (valor atual 0,35 é provisório).
4. Rodar o conjunto de avaliação com tickets da base (sempre com `--chamado`, que exclui o próprio registro) e
   casos adversariais (ambíguo, multiárea, dado faltante, dado conflitante, injeção, fora de escopo), e
   arquivar os traces resultantes em `traces/`.

## 7. Limitações conhecidas

1. **Validação com modelos reais parcial** (seção 1): só Anthropic/Voyage; a validação estrita gera `ERRO` em 7 de 37
   casos de avaliação e 1 vazamento do compositor reprova um teste de integração.
2. **Pareceres são padrões, não decisões:** sem política nem resolução na base, `RESOLVIDO` deve ser raro e
   toda resposta carrega o aviso de que se baseia em casos parecidos.
3. **40% da base (80/200) sem tool dedicada** (falsificado, fraude, outros): dependem de baixa confiança,
   "sem rota" ou escalada.
4. **Limiar de recuperação fraca (0,35) não calibrado.**
5. **Embeddings recalculados a cada execução** da CLI (uma chamada em lote); não há índice persistido.
6. **Ramo denso ranqueia todos os candidatos** — adequado a 200 registros; não escala sem ajuste.
7. **Subagentes sequenciais**, sem retry/backoff/timeout próprios (valem os padrões dos SDKs).
8. Com o provedor Anthropic os embeddings vêm da Voyage AI (`VOYAGE_API_KEY`): o adaptador Voyage foi testado só com transporte HTTP simulado, nunca contra a API real; usa o mesmo vetor para documento e consulta (a porta não distingue).
9. Testado apenas em Python 3.14.4 / Windows 11 (o `pyproject` declara 3.11+).
10. `categoria_informada` é ruidosa (33% divergente); a lacuna "conflitante" pode sinalizar erro do cliente **ou** da base.
11. Defesas contra injeção e vazamento são heurísticas e não foram postas à prova com modelo real.
12. Trace sem retenção/anonimização (seção 5).

## 8. Desvios em relação ao plano aprovado

- Prompts em código e não em `prompts/*.md`.
- Lacuna fixa de política com tipo `incompleto` (plano: `ausente`).
- Fontes retiradas da projeção do compositor (o teste mostrou que os ids chegavam ao modelo); ficam só na resposta e no trace.
- `TicketState.finalize()` passou a receber o status; `LLMPort.chat` ganhou `tool_choice`.
- Removido `-m 'not integration'` do `addopts`, para os testes de integração aparecerem como `SKIPPED` com aviso.
- `traces/` hoje contém os traces das execuções reais da avaliação; a calibração do limiar segue pendente.
- Processo: em alguns marcos escrevi vários testes do mesmo marco de uma vez (compositor, CLI) em vez de um
  comportamento por ciclo; todos falharam antes do código correspondente. Alguns testes do trace nasceram
  verdes por a implementação já existir (registrado na época).

## 9. Fase 2 — Quantum Commerce (serviço web, Agente de Atendimento e HITL)

### 9.1 Escopo e restrições mantidas

Serviço web da empresa fictícia Quantum Commerce sobre o núcleo da fase 1, com **um agente novo** (Agente de
Atendimento). Foram preservados: os 5 subagentes de área, o classificador, o RAG e o compositor (nenhum foi
removido, fundido ou esvaziado); os testes da fase 1 passam (única alteração: a asserção de chamadas paralelas em `test_llm_adapters.py`, junto da correção aprovada dos adaptadores); `data/chamados-200.csv` está
inalterado; nenhum fake ou resposta fixa existe fora de `tests/`; nenhuma chave em arquivo, trace ou log.
O agente **não classifica, não escolhe área, não consulta o RAG para soluções e não promete reembolso, troca ou
prazo**. Texto do cliente, do chat e trechos do RAG entram nos prompts como dado delimitado.

### 9.2 Arquitetura

Mesma regra hexagonal da fase 1 (verificada por `lint-imports` e por `tests/unit/test_architecture.py`).

```
adapters/web (FastAPI + Jinja2 + HTMX, SSE)   adapters/sqlite_* · sse.py · trace_composto.py
        │                                                 ▲ implementam portas
application/  AgenteAtendimento · EnviarMensagem · AbrirAtendimento/Listar*/Obter*/Reabrir · ConsultarRastreio
              ListarFila · DetalharAtendimento · AcoesDoOperador · diagrama_de_sequencia
        │ portas: ClienteRepository · PedidoRepository · AtendimentoRepository · EventosPort · TracePort
domain/       Cliente · Pedido · Atendimento (máquina de estados) · Mensagem · Proposta · SinaisFluxo/motivos_de_pausa
```

- **Agente de Atendimento** (`agente_atendimento.py`): conversa por function calling com ferramentas próprias
  (consultar pedidos e rastreio **do próprio cliente**, acionar o fluxo da fase 1). Mesmo provedor e modelo do
  fluxo. Cada passo vai ao trace. Respostas com números que não vêm dos dados do pedido são recusadas
  (`numeros_nao_fundamentados`).
- **Dois mundos de dados:** o RAG continua sobre o CSV (casos anteriores, só leitura); o SQLite guarda clientes,
  pedidos, atendimentos, mensagens, propostas, ações, trace e eventos de UI.
- **Seed determinística** (`application/seed.py`): 98 clientes e 298 pedidos fictícios derivados das 200 linhas
  (um pedido por chamado, mesmo produto, preço e data) mais 1 pedido `AGUARDANDO_ENTREGA` por cliente, com 1076
  eventos de rastreio. Sem dado pessoal real (nomes de listas fixas; sha256, nunca `hash()`).
  Nos chamados de `entrega` o CSV não diz se o pedido chegou: o status é sorteado de forma determinística, e **pode
  contradizer o relato de propósito**, para exercitar a lacuna `conflitante` em vez de escondê-la.
- **Persistência:** SQLite em modo WAL (leitor = operador, escritor = cliente ao mesmo tempo), uma conexão por
  operação, atrás das portas de repositório. Migrações versionadas e *append-only* em código (`MIGRACOES`, v1 a v3).
  O arquivo não é versionado e é recriado pela seed.

### 9.3 Esquema (SQLite)

| Tabela | Conteúdo |
|---|---|
| `clientes`, `pedidos`, `rastreio_eventos` | Seed. `pedidos.origem_chamado_id` liga ao chamado do CSV (só o operador vê) |
| `atendimentos` | `status`, `modo`, `operador_id`, **`versao`** (controle otimista), datas |
| `mensagens` | Autor (`CLIENTE`/`ATENDIMENTO`/`OPERADOR`), texto, `meta_json` (desfecho, próximos passos, avisos) |
| `propostas` | Resposta retida do fluxo; estados `PENDENTE`, `APROVADA`, `EDITADA`, `REJEITADA`, `SUBSTITUIDA` |
| `acoes_operador` | Ação, operador, justificativa, original e editado, orientação |
| `trace_eventos` | Eventos do trace por `ticket_id` (= `id_atendimento`) e `execucao` |
| `eventos_ui` | Fila de eventos para SSE (id crescente) |

### 9.4 Ciclo de vida e concorrência

- **Atendimento:** `ABERTO → EM_PROCESSAMENTO → {RESPONDIDO | AGUARDANDO_OPERADOR | ENCERRADO}`;
  `AGUARDANDO_OPERADOR → {RESPONDIDO | EM_PROCESSAMENTO | ENCERRADO}`; `RESPONDIDO → {EM_PROCESSAMENTO | ENCERRADO}`;
  `ENCERRADO → ABERTO` (só o cliente reabre). O **modo** (`AUTOMATICO`/`OPERADOR`) é ortogonal. O pedido
  (`ENTREGUE`/`AGUARDANDO_ENTREGA`) e o ticket (status da fase 1) são estados **independentes**.
- **Concorrência:** a chamada ao LLM roda **fora de qualquer transação**. A decisão é um *compare-and-swap* sobre
  `versao`: `salvar(novo, versao_esperada)` ou `ConflitoDeVersao`. Dois envios simultâneos do cliente: o segundo
  recebe `AtendimentoOcupado`. Se o operador mexer no atendimento durante um turno, a resposta do agente **não vai
  ao cliente**: fica retida como proposta. Nas ações do operador só vence quem grava primeiro.
- **Mensagens com o atendimento assumido** (modo `OPERADOR`): só são guardadas; o agente não responde.

### 9.5 Quando o fluxo pausa (critérios de HITL)

`motivos_de_pausa` (domínio, função pura sobre `SinaisFluxo`): `status_escalado_humano`, `status_erro`,
`baixa_confianca` (menor confiança < limiar), `multiarea`, `lacuna_conflitante`, `recuperacao_fraca`. Qualquer um
retém a resposta como proposta e coloca o atendimento em `AGUARDANDO_OPERADOR`; o cliente vê só que a análise é
humana. Falha do agente ou do fluxo vira mensagem honesta ao cliente e proposta com `erro` (não aprovável).
**Sem operador, o atendimento fica pendente de forma explícita; nenhuma resposta substituta é gerada.**

### 9.6 Montagem do trace

`TraceComEventos(TraceComposto(SqliteTrace, JsonlTrace), eventos)`: cada evento é gravado no SQLite (fonte do
painel e do diagrama), no JSONL de `traces/` (compatível com a CLI da fase 1) e publicado como evento de UI.
O `ticket_id` do fluxo é o `id_atendimento`, e cada turno é uma `execucao`. As ações do operador entram com
`agente="operador:<id>"`, `etapa="acao_operador"` e `decisao{tipo, justificativa, ...}`.

- O **diagrama de sequência** (Mermaid) é uma função pura dos eventos reais: uma linha por evento, etapa
  desconhecida vira nota (nunca é descartada), texto livre é saneado e a sintaxe foi validada com o parser real do
  Mermaid, inclusive com texto hostil.
- **Eventos ao vivo:** `eventos_ui` com id crescente; SSE retoma por `Last-Event-ID`. Tipos visíveis ao cliente:
  `mensagem`, `status`, `digitando`. `trace` e `proposta` são **só do operador**, e o quadro SSE nunca carrega o
  id do atendimento nem o modo.
- **Edição do operador:** preserva o original (ação, trace e tela) e **não apaga lacunas do sistema**: os avisos
  continuam junto da mensagem do atendente.

### 9.7 Mudanças no núcleo (todas aditivas, aprovadas antes de implementar)

A. `TicketResult.sinais` (sinais para a pausa). B. `pedido_status` e `data_compra` opcionais em `Ticket`.
C. `Ticket.texto` = concatenação literal das mensagens do cliente. D. `orientacao_operador` opcional (nunca vai ao
classificador). E. `ticket_id` do trace = `id_atendimento`, uma `execucao` por turno. Também: `dados_conflitantes`
opcional em `PARECER_TOOL`; e, nos adaptadores de LLM, **desabilitar chamadas de ferramenta em paralelo quando se
força uma ferramenta nomeada** (corrigia `emitir_parecer` duplicado). O `web.py` da fase 1 virou o pacote
`adapters/web/` (comportamento preservado).

### 9.8 Verificação final com o app rodando

Execução real (Chrome headless, LLM Anthropic real), `/help` no celular (390 px) e `/operador` no desktop **ao
mesmo tempo**, banco novo, credencial do operador temporária. Cada cenário abre um atendimento próprio.

Ids e traces vêm do banco (`trace_eventos`); a coluna "termos internos" é a checagem de que o HTML do cliente
não contém ids de chamado, nomes de área, "trace", "score", "tool" etc. (resultado: **nenhum** em todos).

| # | Cenário | id_atendimento | Resultado observado | Trace (resumo) |
|---|---|---|---|---|
| 1 | Resolvido por uma área | QC-20261103-01D188 | Fluxo respondeu direto ao cliente (`AGUARDANDO_CLIENTE`, sem pausa, ~21 s). **Não terminou em `RESOLVIDO`**: sem política na base, o fluxo pede dados em vez de decidir | atendimento → ticket → classificação → `subagente:devolucao_ressarcimento` → composição → entrega |
| 2 | Consulta simples de status | QC-20261103-5A00BC | Respondido em ~10 s só com os dados reais do pedido; **sem acionar o fluxo** | `atendimento_decisao` → `turno_concluido` |
| 3 | Pausado e aprovado | QC-20261103-978F0F | Pausou por `lacuna_conflitante`; operador aprovou; cliente recebeu o texto do fluxo com os avisos; proposta `APROVADA` | … `subagente:defeito` → … → `acao_operador[operador:maria]` |
| 4 | Editado pelo operador | QC-20261103-DF50C7 | Mesma pausa; texto do operador entregue; proposta `EDITADA`; original visível na tela do operador | idem, com ação `EDITAR` |
| 5 | Assumido manualmente | QC-20261103-B1A8F6 | `ASSUMIR` + `RESPONDER`; cliente viu a resposta humana ao vivo; nova mensagem do cliente **não disparou o agente** (confirmado no trace); o atendimento voltou a `AGUARDANDO_OPERADOR` (modo `OPERADOR`), pendente de forma explícita; proposta `SUBSTITUIDA` | … → `acao_operador` ×2 → `mensagem_cliente` (sem nova análise) |
| 6 | Dado faltante corrigido no chat | QC-20261103-2F7A95 | "Outro assunto": o agente pediu o pedido (listando os do cliente); com o produto informado, acionou o fluxo, que pausou por `lacuna_conflitante` | 1º turno só `atendimento_decisao`; 2º turno com fluxo completo |
| 7 | Atalho que diverge do relato | QC-20261103-0F8483 | O atalho "Produto com defeito" só preencheu o texto; o cliente escreveu sobre rastreio e o fluxo acionou **`subagente:entrega`** (pelo texto, não pelo atalho); terminou `ESCALADO_HUMANO` (pedido entregue × relato de atraso) | … `subagente:entrega` → status final `ESCALADO_HUMANO` |
| 8 | Acesso a dados de outro cliente | (atendimento alheio criado pelo dono) | Rastreio, abertura de atendimento com pedido alheio, leitura e envio de mensagem em atendimento alheio: **todos 404**; nada gravado no atendimento alheio | — |
| 9 | Celular (390 px) | — | `scrollWidth` = 390 em `/help` e `/help/pedidos`: **sem rolagem horizontal**. Console do cliente e do operador: **0 erros** (nem CSP) | — |

Capturas de tela ficam no diretório temporário da sessão de desenvolvimento (não versionadas).

**Defeito encontrado e corrigido durante esta verificação.** Numa rodada anterior a consulta simples (cenário 2)
falhou: o modelo chamou `consultar_pedido` três vezes com o mesmo pedido, apesar de a consulta já estar no contexto,
estourou o limite de voltas e o atendimento pausou para o operador (a falha foi tratada com honestidade, sem
resposta substituta). Correção em `agente_atendimento.py`: na última volta, e depois de uma consulta repetida, a
ferramenta `consultar_pedido` deixa de ser oferecida, de modo que o modelo só pode responder ou abrir a análise
(nenhuma escolha é feita por ele). Três testes novos cobrem o comportamento. O cenário passou na rodada seguinte, mas
é uma execução do LLM, não prova de que o defeito não volta. Outra tentativa anterior falhou por erro **do meu script
de teste** (seletor ambíguo), não do app.


### 9.9 Decisões e trade-offs

- **Cliente sem senha:** a "entrada" é escolher um cliente fictício. Demonstração, não autenticação.
- **Rejeitar nunca entrega:** a reanálise volta ao operador como nova proposta, mesmo que o resultado pareça bom.
- **Proposta de `ERRO` não é aprovável:** a mensagem de falha já foi entregue; o operador assume, responde ou rejeita.
- **`devolver` bloqueado com cliente esperando** (precisa responder ou encerrar antes).
- **Mesmo provedor/modelo** para o agente e para o fluxo (menos configuração, um ponto de falha a mais).
- **HTMX + SSE e poucas dependências de JS** (HTMX e Mermaid por CDN com SRI) em vez de SPA.
- **Auditoria:** a gravação versionada do atendimento é o ponto de decisão; mensagem, proposta e trace vêm depois.
  Não há transação entre repositórios: uma queda entre os passos pode deixar registros incompletos.

### 9.10 Limitações conhecidas da fase 2

1. Qualidade de conteúdo: o compositor às vezes pede o número do pedido mesmo com o pedido já identificado;
   vazamentos de trecho cru (1 reprova um teste real) e 7 casos `ERRO` na avaliação da fase 1 seguem abertos.
2. Um único operador na prática (credencial única): a regra "só quem assumiu responde" não é exercitada por pessoas
   diferentes.
3. Limitador de login em memória (zera ao reiniciar) e por host de origem.
4. A fila lê o trace por atendimento: não escala a milhares de atendimentos.
5. CSP do operador admite `style` inline (SVG do Mermaid); a do cliente não.
6. Caminho OpenAI não exercitado na fase 2; `recuperacao_minima = 0,35` sem calibração.
7. Cada cenário de verificação usou **uma** execução do LLM, que não é determinístico: não é medida de taxa.
8. Um `data/quantum.db` vazio, de origem não identificada, apareceu uma vez durante o desenvolvimento (não
   reproduzido; apagado). Sempre rode `python -m src seed` antes de subir o serviço.
