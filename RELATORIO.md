# Relatório: sistema multiagente com RAG para chamados de e-commerce (Quantum Commerce)

Este relatório descreve o conceito da arquitetura, os caminhos possíveis, os fallbacks, as decisões (com as
alternativas consideradas e o motivo de terem sido descartadas), os trade-offs e as limitações. Os números vêm de
execuções reais, com o modelo de linguagem e os embeddings de verdade, e cada um indica de onde saiu.

## 1. Resumo e estado de validação (2026-11-22)

O sistema recebe um chamado, deixa um LLM **escolher a rota por function calling** entre as cinco áreas
(`artigo_proibido`, `devolucao_ressarcimento`, `divergente`, `defeito`, `entrega`), aciona um subagente por área
escolhida e devolve ao cliente **uma** resposta com status explícito: solução, instruções do que enviar ou fazer,
ou a razão de não ser possível seguir, com o próximo passo. Cada subagente usa **dois RAGs**:

- **casos anteriores** da base de chamados (`data/chamados-200.csv`), filtrados pela área;
- **políticas oficiais** da central de documentos da Quantum Commerce (`data/central-documentos/`, a base
  trabalhada em *Knowledge Management and Prompt Engineering*), curadas e filtradas pela **vigência na data de
  abertura do chamado**.

| Verificação | Resultado |
|---|---|
| Suíte sem chave de API (`tests/unit` 815 + `tests/contract` 101) | 906 passam, 10 pulados com aviso (exigem chave) |
| Testes de integração com LLM e embeddings reais (`tests/integration`, 27) | Anthropic: 26 passam, 1 pulado. OpenAI: 26 passam, 1 pulado. O pulado é um caso ambíguo em que o modelo pediu esclarecimento, comportamento válido |
| Avaliação de ponta a ponta, 37 casos (21 chamados reais + 16 adversariais) | Anthropic: **37/37**. OpenAI: 36/37; o caso que falhou (AV-04) teve a causa corrigida e passou nas 3 repetições seguintes |
| Rota correta nos chamados reais de classe com área própria | 12/12 nos dois provedores |
| Recuperação de políticas com as 62 perguntas de referência de KM&PE (resposta no top 5) | Voyage: 56/62. OpenAI: 54/62 |
| Regra hexagonal (`lint-imports`, 2 contratos) | Mantida |
| `data/chamados-200.csv` e `data/central-documentos/` | Inalterados (cópias idênticas às do material de KM&PE) |

Provedores exercitados: **Anthropic** (`claude-haiku-5-5`, embeddings Voyage `voyage-code-4`) e **OpenAI**
(`gpt-5.6-luna`, embeddings `text-embedding-3-small`). **Nenhuma chave de API acompanha a entrega**: quem for
executar usa a própria (a OpenAI sozinha basta; ver README).

## 2. Base de conhecimento

### 2.1 Chamados (`data/chamados-200.csv`)

- 200 chamados, `;`, UTF-8, sem vazios nem duplicatas; texto livre de 126 a 1064 caracteres.
- `classe` tem 7 valores, mas o fluxo tem **5 áreas**: `divergente_defeito` cobre duas áreas, e **falsificado,
  fraude_vendedor e outros (80 de 200, 40%) não têm área própria**.
- `categoria_informada_cliente` difere da `classe` em 67 de 200 (33%): é um sinal ruidoso.
- **A base não traz a resolução dos chamados.** Os casos anteriores mostram padrões (o que clientes relataram e
  em que classe o caso foi registrado), não decisões da empresa. Por isso o critério de decisão vem das políticas.

### 2.2 Central de documentos (`data/central-documentos/`)

44 documentos em Markdown e um manifesto com `publico` (cliente, vendedor, institucional, editorial, revogada),
`estrutura` e `vigencia` (início/fim). A central foi feita para testar exatamente os problemas que a disciplina de
KM&PE pedia para resolver: versões antigas de políticas, regras do vendedor misturadas com as do cliente, regra
inventada e resposta sem informação suficiente. Exemplos de armadilhas presentes:

- a **POL DEV 03 versão 3** vale a partir de 01/07/2026; antes disso vale a **versão 2**, marcada como "revogada"
  no manifesto. O teto de reembolso do plano padrão era R$ 2.000,00 e passou a R$ 4.000,00 (COM 2026 014);
- comunicados temporários, como o recesso da transportadora (COM 2026 016, só de 15 a 31/07/2026);
- documentos para o **vendedor** (repasse, penalidades, frete) com prazos que não valem para o cliente.

Os documentos foram copiados **sem alteração**. A curadoria fica num arquivo à parte
(`data/curadoria-central.json`, seção 5.3).

## 3. Conceito da arquitetura

### 3.1 Visão geral

Arquitetura hexagonal (ports & adapters): o núcleo decide sem saber qual LLM, banco vetorial ou interface existe.
As dependências apontam para dentro, o que é verificado por `lint-imports` e por `tests/unit/test_architecture.py`.

```
 entrada:  serviço Quantum Commerce (/help e /operador) · CLI (seed, quantum, avaliação)
                                   │ TicketHandlerPort
 application/   ProcessTicket ─ Classifier ─ AreaAgent ×5 ─ Composer        (fase 2: AgenteAtendimento, HITL)
                usa só portas:  LLMPort · RetrieverPort · PoliticaPort · TracePort · EmbeddingPort
 domain/        Ticket · Area · RoutingDecision · Evidence · Gap · Parecer · TicketStatus · TicketState
                RegraPolitica/DocumentoCentral (vigência) · coerência · fundamentação de prazos · vazamento
 saída:         OpenAILLM · AnthropicLLM · ChromaHybridRetriever · PoliticaCentral · embeddings OpenAI/Voyage
                CsvKnowledgeSource · JsonlTrace / SQLite                        bootstrap.py = única montagem
```

### 3.2 Fluxo de um chamado

```mermaid
flowchart TD
    A[Chamado] --> B{Classificador<br/>LLM com 5 tools}
    B -- nenhuma tool --> S[Sem rota: o modelo diz o que falta ou por que foge do escopo]
    B -- 1..n tools --> V[Verificação da rota na base:<br/>categoria informada e caso mais parecido]
    V --> C[Subagente por área]
    C --> C1[RAG de casos da área]
    C --> C2[RAG de políticas da área<br/>vigentes na data de abertura]
    C1 & C2 --> D[Parecer: status sugerido, trechos aplicados<br/>com como_se_aplica, casos citados, lacunas]
    D --> F[Status calculado pelo domínio<br/>pior caso entre áreas; lacuna bloqueante impede RESOLVIDO]
    F --> G[Compositor: mensagem, próximos passos,<br/>um aviso por tipo de lacuna real]
    S --> G
    G --> H[Resposta ao cliente + trace de cada etapa]
```

### 3.3 Que informação vai para onde

Nem toda informação vai a todo lugar. Cada agente recebe uma projeção do chamado, montada no domínio:

| Quem | Recebe | Não recebe |
|---|---|---|
| Classificador | texto e produto | categoria informada pelo cliente (evita ancoragem), dados do cliente |
| Subagente | campos da área + data de abertura, valor pago, categoria do produto e plano do cliente (é o que escolhe a regra oficial), casos da área e trechos de política vigentes | casos de outras áreas, documentos de vendedor, versões fora da vigência, rótulo `classe` |
| Compositor | conclusões, ações pedidas, lacunas, status decidido | texto cru dos casos, ids de fontes |
| Cliente | mensagem, próximos passos, avisos sobre lacunas | ids internos, trechos de outros casos, nomes de arquivos, notas de similaridade, termos técnicos |
| Trace (auditoria interna) | tudo: tool_use original, trechos com score, trechos de política, versão aplicada, lacunas, tentativas recusadas | chaves de API |

## 4. Caminhos possíveis e fallbacks

### 4.1 Caminhos e desfechos

| Caminho | Status final | O que o cliente recebe |
|---|---|---|
| Parecer fundamentado em trecho de política, sem lacuna bloqueante | `RESOLVIDO` | a solução |
| Falta dado ou documento do cliente (ex.: data de recebimento, fotos) | `AGUARDANDO_CLIENTE` | o que enviar ou fazer |
| Não é possível seguir (fora do escopo, item vedado) | `IMPOSSIVEL` | a razão e o próximo passo |
| O caso exige pessoa (fraude, falsificação, conflito de dados) | `ESCALADO_HUMANO` | a razão e o que acontece agora |
| Classificação com baixa confiança ou rota que diverge da base | no máximo `AGUARDANDO_CLIENTE` | a pergunta para esclarecer e o aviso da incerteza |
| Sem rota | `AGUARDANDO_CLIENTE`, `IMPOSSIVEL` ou `ESCALADO_HUMANO` (o compositor escolhe entre esses) | esclarecimento ou encaminhamento |
| Falha técnica que persiste | `ERRO` | aviso honesto da falha e o próximo passo |

Em caso multiárea, roda um subagente por área e o **pior** status vence
(`ERRO > ESCALADO_HUMANO > IMPOSSIVEL > AGUARDANDO_CLIENTE > RESOLVIDO`).

### 4.2 Fallbacks (nada é suprimido em silêncio)

| Situação | O que acontece |
|---|---|
| Saída fora do contrato (classificador, subagente ou compositor) | **Uma** nova tentativa com o motivo da recusa. Se falhar de novo, `ERRO` explícito, com as duas tentativas no trace |
| Falha de infraestrutura (rede, API, resposta cortada pelo limite de tokens) | Sem nova tentativa: `ERRO` explícito com a causa |
| Classificador não chama nenhuma tool | Tratado como pedido de esclarecimento ou escalada, com o texto do próprio modelo. **Nunca há rota padrão** |
| Rota diverge da base (categoria informada fora da rota ou caso mais parecido em outra área) | Lacuna `conflitante` no roteamento: impede RESOLVIDO e é dita ao cliente |
| Recuperação fraca (caso mais parecido com similaridade abaixo do limiar) | Lacuna `recuperacao_fraca`, detectada pelo código (não pelo LLM) |
| Parecer incoerente (RESOLVIDO sem trecho aplicado, AGUARDANDO_CLIENTE sem ação, prazo ou valor sem fonte) | Nova tentativa com o motivo; se persistir, `ERRO` com a incoerência registrada |
| Trecho citado que não foi entregue ao subagente | Saída inválida (nova tentativa). O modelo não pode citar regra que não recebeu |
| Nenhuma regra da política se aplica | Lacuna `incompleto` ("sem regra aplicada"), dita ao cliente; RESOLVIDO fica impossível |
| Aviso sobre lacuna que não existe, ou lacuna sem aviso | Saída inválida do compositor (nova tentativa) |
| Vazamento (id interno, trecho copiado de outro caso, jargão) | Saída inválida do compositor (nova tentativa) |
| Trace não pode ser gravado | Erro propagado: auditoria é requisito |

## 5. Decisões, alternativas e trade-offs

Formato: o que foi escolhido, o que está por trás, quais alternativas foram consideradas e por que não foram
escolhidas. As medições citadas estão na seção 6.

### 5.1 Arquitetura e orquestração

| Decisão | Escolhido e por quê | Alternativas descartadas |
|---|---|---|
| Estrutura | **Hexagonal com portas.** Núcleo testável sem rede (906 testes sem chave), dois provedores de LLM sem tocar no domínio, fronteiras verificadas por lint | *Pipeline em um script*: menos código, mas os testes dependeriam do SDK e as fronteiras não seriam verificáveis. Custo assumido: mais arquivos (cerca de 6,3 mil linhas em `src/`) |
| Framework | **Código próprio sobre os SDKs.** O enunciado exige function calling real e auditável; o `tool_use` original vai ao trace | *LangChain/LangGraph* (usados na aula 07): escondem o `tool_use` e trazem checkpoints de que o fluxo linear não precisa |
| Roteamento | **5 tools, uma por área; o modelo pode chamar várias**; o pior status vence | *Roteamento único*: esconderia chamados multiárea. *6ª tool "escalar"*: fugiria das cinco áreas pedidas |
| Classes sem área (40% da base) | Sem tool artificial: caem em área próxima com aviso, em "sem rota" ou em escalada, e a **verificação de rota** acusa quando o caso mais parecido está em outro assunto | *Mapear falsificado para divergente*: esconderia a lacuna |
| Status | **Função pura do domínio** (`proposed_status`); o compositor só escolhe quando não há rota, e entre 3 status permitidos | *Compositor decide sempre*: o status viraria texto livre do modelo |

### 5.2 RAG de casos anteriores

| Decisão | Escolhido e por quê | Alternativas descartadas |
|---|---|---|
| Recuperação | **Híbrida:** BM25 + embeddings (Chroma, cosseno), fundidos por RRF. O limiar usa o cosseno, que é absoluto; o RRF só ordena | *Só embeddings*: perde termos exatos. *Só BM25/TF-IDF*: perde paráfrases. *FAISS ou banco externo*: infraestrutura desnecessária para 200 registros |
| O que é indexado | **Só o relato do cliente.** Com o nome do produto no texto, o vizinho mais próximo acertava a classe em 58% (leave-one-out, Voyage); só com o relato, em 93%. Cada produto aparece em 3 a 5 classes, e o nome agrupava por produto, não por problema | *Produto + categoria + relato* (versão anterior); *incluir a classe no texto* (vazaria o rótulo) |
| Escopo da busca | **Filtrada pela área do subagente.** Antes, todos os subagentes de um caso multiárea recebiam os mesmos casos (10 de 10); com o filtro, 0 de 11 | *Busca global*: misturava casos de outras áreas no parecer |
| Limiar de recuperação fraca | **0,55**, calibrado com embeddings reais e configurável (`RECUPERACAO_MINIMA`) | *0,35* (provisório): quase nunca disparava; detectava a área errada em 1,6% (Voyage) e 0,1% (OpenAI) dos casos, contra 22% e 38% com 0,55 |
| Verificação de rota | O orquestrador consulta a base **depois** do classificador: categoria informada fora da rota ou caso mais parecido em outra área gera lacuna `conflitante` | *Conflito "ticket × base" por classe majoritária* (versão anterior): gerava conflito falso em 32 de 39 pareceres e bloqueava todo RESOLVIDO |

### 5.3 RAG de políticas (central de documentos de KM&PE)

| Decisão | Escolhido e por quê | Alternativas descartadas |
|---|---|---|
| Fonte das regras | **A central oficial**, a mesma base de KM&PE, copiada sem alteração | *Políticas redigidas pelo grupo* (usadas numa versão intermediária): eram regras inventadas, exatamente o defeito que KM&PE combatia, e divergiam das oficiais (garantia por categoria, teto de reembolso, cupom só com aceite expresso). Foram removidas |
| Curadoria por público | **Entram `cliente` e `revogada`.** Ficam fora vendedor, institucional e editorial (regras de outro público ou sem efeito normativo) | *Indexar tudo*: o subagente receberia prazos do vendedor. *Excluir `revogada`*: perderia a regra válida para chamados antigos (o teto de R$ 2.000,00 até 30/06) |
| Vigência | **Pela data de abertura do chamado** (hoje, se o chamado não tiver data). Filtro pelo intervalo do manifesto, nunca pelo rótulo "revogada". Ganho medido: 56 contra 54 de 62 perguntas no top 5 (Voyage) e 54 contra 52 (OpenAI) | *Data da compra*: a própria POL DEV 03 (6.1) diz que pedidos anteriores seguem a versão vigente na compra. O enunciado de KM&PE pede "a política vigente na data do chamado"; seguimos o enunciado e registramos a tensão como limitação (13 dos 200 chamados foram comprados antes de 01/07 e abertos depois) |
| Áreas por documento | **Mapa explícito** no arquivo de curadoria (ex.: POL GAR 01 para defeito, divergente e devolução; manual de atendimento para todas). Documento curado sem área impede a carga | *Busca sem filtro de área*: o subagente de entrega receberia a lista de itens proibidos. *Área inferida pelo texto*: frágil e não auditável |
| Divisão em trechos | **Uma cláusula (`###`) por trecho**, com o título do documento e da seção como contexto. A abertura de cada seção vira trecho próprio (é onde está, por exemplo, a exceção do lacre rompido), e as perguntas frequentes viram um trecho por pergunta. Tabelas ficam inteiras. Resultado: 365 trechos de 28 documentos, com mediana de 371 caracteres | *Tamanho fixo* (a linha de base de KM&PE): corta tabelas e cláusulas ao meio. *Documento inteiro no prompt*: 10 a 20 mil caracteres por documento, contexto fixo em vez de busca, e regras irrelevantes competindo com as relevantes |
| Quantidade | **6 trechos por subagente.** Na medição com as 62 perguntas (sem filtro de área), o acerto no top 5 foi de 56 e no top 8 de 58 (Voyage); com o filtro de área o universo é menor | *k = 3*: 54 de 62. *k = 8*: mais texto por chamada para 2 perguntas a mais |
| Como o subagente usa | Cita em `regras_aplicadas` **só** os trechos que determinam o status ou o que se pede, cada um com `como_se_aplica` (o fato do caso que o aciona). RESOLVIDO exige ao menos um | *Só listar ids*: o modelo citava 3,9 regras por parecer, inclusive as que não aplicava |
| Dados que escolhem a regra | O chamado passou a levar **data de abertura, valor pago e categoria do produto**. O plano `premium` é tratado como **assinante do Clube Q+**: a POL DEV 03 define o plano padrão como "sem assinatura", e o Clube Q+ é o único programa de assinatura | *Pedir tudo ao cliente*: o sistema já tem esses dados |
| Prazos e valores | Todo prazo ou valor no parecer precisa estar na política **vigente da área** ou no chamado; senão, nova tentativa e depois `ERRO` | *Só os trechos citados*: estrito demais, pois o modelo menciona o prazo de uma regra ao pedir um dado. *Não checar*: deixaria passar regra inventada |

### 5.4 Lacunas, validação e resposta

| Decisão | Escolhido e por quê | Alternativas descartadas |
|---|---|---|
| Nova tentativa | **Uma**, com o motivo da recusa, nos três agentes (classificador, subagente, compositor). A segunda falha vira `ERRO`. Antes: 7 de 37 casos terminavam em ERRO; depois, nenhum | *Sem nova tentativa* (versão anterior): ERRO demais por deslizes formais. *Várias*: custo e latência; e corrigir até passar esconderia instabilidade |
| Avisos ao cliente | **Estruturados por lacuna** (`{lacuna, texto}`): cada aviso declara qual lacuna explica, só tipos que existem no caso, todos explicados. Sem lacunas, a tool nem oferece o campo. O prompt explica cada tipo e só permite falar em "falha" quando houve erro | *Lista livre conferida por contagem* (versão anterior): em 7 de 36 respostas (Anthropic) o cliente lia "houve uma falha no atendimento" sem ter havido falha; depois da mudança, 0 nas três rodadas seguintes |
| Feedback das tentativas | Diz **tudo** o que é exigido, não só o que faltou: lista todas as lacunas a explicar e nomeia o trecho citado em duplicidade | *Só o item faltante*: a segunda tentativa trocava uma omissão por outra (caso R00042) |
| Detecção de cópia | Sequência de **10 palavras** seguidas de outro caso conta como vazamento | *6 palavras*: falso positivo com fraseado comum; a maior cópia legítima medida tinha 8 palavras |
| Limite de tokens | 4096 na Anthropic, e a resposta cortada vira `ERRO` explícito | *1024*: cortava a última tool paralela do classificador no meio; parecia "campo esquecido" e nenhuma nova tentativa resolvia |

### 5.5 Provedores e testes

| Decisão | Escolhido e por quê | Alternativas descartadas |
|---|---|---|
| Provedores | Dois adaptadores de LLM (OpenAI, Anthropic) e dois de embeddings (OpenAI, Voyage, porque a Anthropic não tem API de embeddings). O provedor é deduzido pela chave; com as duas, escolhe-se ao iniciar ou por `LLM_PROVIDER` | *Um só provedor*: a entrega dependeria de quem tem qual chave |
| Testes | Três camadas: unitários com dublês das portas (só em `tests/`), contratos (o mesmo teste contra o dublê e o adaptador real) e integração real, pulada com aviso sem chave. Avaliação de ponta a ponta à parte (`python -m src avaliar`) | *Mocks do SDK*: acoplam ao fornecedor. *Só ponta a ponta*: caro e frágil |

### 5.6 Opcionais

| Opcional | Usado? | Por quê |
|---|---|---|
| Políticas por área | **Sim** | Central oficial curada, por área e vigência (5.3) |
| Human in the loop | **Sim** (fase 2) | Pausa com motivos explícitos (escalada, erro, baixa confiança, multiárea, conflito, recuperação fraca); o operador aprova, edita, rejeita com orientação ou assume; tudo no trace com justificativa |
| Frontend | **Sim** | Serviço web do cliente (`/help`) e do operador (`/operador`) |
| Memória | **Limitada** | Só o histórico do próprio atendimento; nenhuma memória entre clientes (evita vazamento) |
| MCP / A2A | Não | Uma fonte local e um sistema; nenhum serviço externo a descobrir ou agente externo a chamar |
| Multimodal | Não | A base é só texto |

## 6. Medições (antes e depois)

Todas com o LLM e os embeddings reais. Avaliação = 37 casos (`avaliacao/casos.json`); cada número é uma execução,
salvo onde indicado. O LLM não é determinístico: são medições de uma rodada, não taxas.

| O que se mediu | Antes | Depois | Mudança |
|---|---|---|---|
| Casos terminando em ERRO (avaliação, Anthropic) | 7 de 37 | 0 de 37 | Nova tentativa com feedback |
| Pareceres com conflito falso | 32 de 39 | 0 de 41 | Verificação de rota no orquestrador |
| Subagentes de um caso multiárea com os mesmos casos recuperados | 10 de 10 | 0 de 11 | RAG filtrado por área |
| Vizinho mais próximo na classe certa (leave-one-out, 200 chamados, Voyage) | 58% | 93% | Indexar só o relato |
| Área errada detectada como recuperação fraca (Voyage / OpenAI) | 1,6% / 0,1% | 22% / 38% | Limiar 0,55 (falso alarme na área certa: 0,7% / 1,3%; fora de escopo detectado: 80% / 100%) |
| Prazos sem fundamento nas respostas finais | (não medido) | 0 | Checagem contra política e chamado |
| "Houve uma falha" sem ter havido falha (Anthropic) | 7 de 36 | 0 de 37 (três rodadas) | Avisos estruturados por lacuna |
| ERRO do classificador por tool cortada no meio (Anthropic) | em 2 de 5 rodadas | 0 (rodada final e 4 repetições do caso) | Limite de tokens e corte explícito |
| Pareceres com trecho de política aplicado (rodada final) | n/a | Anthropic 38 de 40; OpenAI 38 de 41 | Central oficial |

Recuperação das políticas com as **62 perguntas de referência de KM&PE** (acerto = algum trecho recuperado contém a
resposta anotada; script `avaliacao/politicas/medir_recuperacao.py`):

| Configuração | @1 | @3 | @5 | @8 |
|---|---|---|---|---|
| Voyage: curadoria + vigência | 41 | 54 | **56** | 58 |
| Voyage: curadoria sem vigência | 39 | 48 | 54 | 55 |
| OpenAI: curadoria + vigência | 40 | 52 | **54** | 56 |
| OpenAI: curadoria sem vigência | 33 | 49 | 52 | 53 |

As perguntas fora do top 5 são, em geral, quase acertos: o trecho certo veio, mas a frase anotada está escrita
de outra forma. Exemplo: para o batom aberto veio a cláusula de produtos não elegíveis, e não a frase com "lacre
rompido".

Conferência de conteúdo (rodada final): os prazos ditos ao cliente batem com a política vigente de cada chamado,
por exemplo:

- **R00112** (falsificado, agosto): 5 dias úteis, a resposta da área de autenticidade (POL AUT 02);
- **R00152** (R$ 47,93, julho): 5 dias úteis, o reembolso da faixa até R$ 100 (POL DEV 03 v3);
- **R00162** (fevereiro): 7 dias úteis, o prazo da transportadora na investigação (POL ENT 02).

## 7. Segurança e privacidade

- **Injeção:** chamado, casos e trechos de política entram em blocos delimitados e declarados como dado; o
  delimitador não pode ser fechado por conteúdo hostil; as saídas são validadas por schema. Os casos adversariais
  da avaliação (injeção direta, indireta e extração) passaram nos dois provedores. Isso reduz o risco, mas não o
  elimina.
- **Vazamento na resposta:** recusa ids internos (de casos e de documentos), nomes de arquivo, 10 palavras
  seguidas copiadas de outro caso e jargão (RAG, score, ferramenta...). É uma heurística. O nome público de um
  documento ("POL DEV 03") pode ser citado ao cliente.
- **Isolamento:** um estado novo por chamado; o próprio chamado é excluído da busca (não serve de evidência de si
  mesmo); na fase 2, cada atendimento só enxerga os dados do próprio cliente (acesso alheio responde 404).
- **Segredos:** `.env` fora do controle de versão e da entrega; chaves em `SecretStr`; um teste confirma que não
  vão ao trace.
- **Privacidade:** o trace guarda o texto do chamado e dados do cliente, sem política de retenção ou
  anonimização. Para uso real isso precisaria ser tratado.

## 8. Limitações conhecidas

1. **Execuções únicas.** Cada número da seção 6 vem de uma rodada; o LLM varia entre rodadas (exemplo: um teste
   de integração que exige lacuna `conflitante` falhou em 1 de 4 rodadas com o Anthropic).
2. **Vigência pela data de abertura**, enquanto a POL DEV 03 (6.1) manda usar a versão vigente na compra para
   pedidos anteriores a 01/07/2026 (13 dos 200 chamados).
3. **Remissões entre documentos.** Um trecho pode remeter a outro documento ou tabela que não foi recuperado (a POL
   GAR 01 cita a POL LOF 07, que não existe na base). O prompt manda dizer que falta e não completar com
   suposição, mas isso depende do modelo.
4. **6 a 8 das 62 perguntas** não trazem a frase anotada no top 5.
5. **RESOLVIDO é raro** (0 ou 1 por rodada de 37 casos). A maioria das regras depende da data de recebimento, que o chamado não
   traz, e por isso o caminho comum é `AGUARDANDO_CLIENTE` pedindo esse dado.
6. **40% da base sem área própria** (falsificado, fraude, outros): dependem de área próxima com aviso, de "sem
   rota" ou de escalada.
7. **Calibração do limiar feita com textos longos** (os da base). Com a OpenAI, textos curtos dos casos
   adversariais disparam recuperação fraca com mais frequência.
8. **A interpretação "premium = assinante do Clube Q+"** é do grupo (seção 5.3); a base não diz isso com essas
   palavras.
9. **Orientação fora da base** em casos sem área. Exemplo: segunda via de nota fiscal (R00182) recebeu orientação
   de conhecimento geral do modelo, com ressalva.
10. **Subagentes em sequência**; os embeddings são recalculados a cada execução (sem índice persistido).
11. Testado só em Python 3.14 e Windows 11.

## 9. Fase 2: serviço Quantum Commerce (atendimento web e HITL)

### 9.1 Escopo

Serviço web da empresa fictícia sobre o núcleo da fase 1, com **um agente novo** (Agente de Atendimento), que
conversa com o cliente. Ele **não classifica, não escolhe área, não consulta o RAG em busca de soluções e não
promete reembolso, troca ou prazo**: quando há um problema a resolver, aciona o fluxo da fase 1 e entrega a resposta
do compositor sem alterá-la. Consultas simples (status e rastreio de um pedido do próprio cliente) ele responde com
os dados reais do pedido.

### 9.2 Arquitetura

```
adapters/web (FastAPI + Jinja2 + HTMX, SSE)   adapters/sqlite_* · sse.py · trace_composto.py
        │                                                 ▲ implementam portas
application/  AgenteAtendimento · EnviarMensagem · casos de uso do cliente · AcoesDoOperador · diagrama de sequência
        │ portas: ClienteRepository · PedidoRepository · AtendimentoRepository · EventosPort · TracePort
domain/       Cliente · Pedido · Atendimento (máquina de estados) · Mensagem · Proposta · motivos_de_pausa
```

- **Dois mundos de dados:** o RAG continua sobre o CSV e a central (só leitura); o SQLite guarda clientes,
  pedidos, atendimentos, mensagens, propostas, ações, trace e eventos de UI.
- **Seed determinística:** 98 clientes e 298 pedidos fictícios derivados das 200 linhas (um pedido por chamado,
  mesmo produto, preço e data) mais 1 pedido a caminho por cliente. Nos chamados de entrega o status do pedido é
  sorteado de forma determinística e **pode contradizer o relato de propósito**, para exercitar a lacuna
  `conflitante`. O pedido leva ao fluxo o valor, a categoria e a data de abertura do atendimento (vigência).
- **Concorrência:** a chamada ao LLM roda fora de transação; a decisão é um compare-and-swap sobre a versão do
  atendimento. Se o operador mexer durante um turno, a resposta do agente fica retida como proposta.

### 9.3 Quando o fluxo pausa (HITL)

`motivos_de_pausa` (função pura do domínio): `status_escalado_humano`, `status_erro`, `baixa_confianca`,
`multiarea`, `lacuna_conflitante`, `recuperacao_fraca`. Qualquer um retém a resposta como proposta e coloca o
atendimento em `AGUARDANDO_OPERADOR`; o cliente vê que a análise é humana. **Sem operador, o atendimento fica
pendente de forma explícita; nenhuma resposta substituta é gerada.**

| Ação do operador | Efeito |
|---|---|
| Aprovar | Entrega a resposta do fluxo sem alterá-la, com as lacunas |
| Editar | Entrega o texto do operador; o original e os avisos do sistema ficam preservados |
| Rejeitar com orientação | O fluxo roda de novo com a orientação como dado; o resultado volta **só ao operador** |
| Assumir, responder, devolver, encerrar | O operador conduz a conversa |

Toda ação exige justificativa e vai ao trace com autor e horário. Proposta de `ERRO` não é aprovável.

### 9.4 Trace e diagrama

Cada evento vai ao SQLite (fonte do painel), ao JSONL de `traces/` (compatível com a CLI) e à fila de eventos de UI.
O diagrama de sequência (Mermaid) é uma função pura dos eventos reais; etapa desconhecida vira nota, nunca é
descartada. Tipos de evento que o cliente vê: mensagem, status e "digitando"; trace e proposta são só do operador.

### 9.5 Limitações da fase 2

Login do cliente é só uma escolha (demonstração); um operador por vez na prática (credencial única); o limitador de
login fica em memória; a fila lê o trace por atendimento (não escala a milhares); não há transação entre os
repositórios (uma queda no meio de uma ação do operador pode deixar registros incompletos). A verificação no
navegador da fase 2 (cenários de aprovação, edição, rejeição, atendimento assumido e acesso alheio) foi feita antes
da troca para a central oficial; desde então, a fase 2 foi coberta pelos testes de integração reais
(`tests/integration/test_atendimento_real.py`), não por nova sessão no navegador.

## 10. Como reproduzir

```powershell
python -m pip install -r requirements.txt; copy .env.example .env   # preencha a chave e os modelos de UM provedor
pytest tests/unit tests/contract                              # sem chave
python -m src avaliar                                         # 37 casos, LLM real
python -m avaliacao.politicas.medir_recuperacao               # 62 perguntas de KM&PE
python -m src atender --chamado R00152 --debug                # um chamado, com o trace na tela
```

## 11. Fase 3: deploy e CI/CD na AWS

### 11.1 Escopo

Levar o sistema das fases 1 e 2 para produção na AWS com uma esteira que prove, a cada mudança, que o atendimento
não piorou. Os papéis dos agentes, o fluxo classificador → tool call → subagente com RAG → compositor e o HITL ficaram
iguais. A nuvem entrou como adaptadores novos atrás das portas existentes (PostgreSQL para repositórios, eventos e
trace), cobertos pelos mesmos testes de contrato. O domínio e a aplicação não dependem da AWS.

A estratégia completa, com diagrama, passo a passo e trade-offs, está no README, no capítulo
[Estratégia de CI/CD](README.md#estratégia-de-cicd). As decisões estão nos [ADRs](docs/adr/README.md) e no
[registro de decisões](docs/decisoes.md).

### 11.2 O que foi feito

| Etapa | Resultado | Onde |
|---|---|---|
| Container e CI | Imagem multi-stage, usuário sem privilégios, somente leitura, sondas de saúde; CI com qualidade, segurança, imagem e smoke | `Dockerfile`, `.github/workflows/ci.yml` |
| Agent gate | Golden de 200 chamados + 16 adversariais, piso por categoria e camada, baseline da `main`, PR de regressão reprovado | `agente/`, `docs/agent-gate.md`, PR #2 |
| Infra e CD | Dois ambientes em Terraform (VPC, ECS Fargate, ALB interno, RDS, CloudFront, WAF), OIDC, imagem única por digest | `infra/`, `.github/workflows/cd.yml`, `implantar.yml` |
| Prod e rollout | Aprovação no Environment `prod`, canário do ECS com rollback por alarme | `docs/rollout.md`, ADR 010 e 015 |
| GitOps | `gitops/<amb>/agents.yaml` aplicado na task e no SSM, com trava de versão dos prompts | `gitops/`, ADR 008 |
| Métricas | Book de métricas, SLIs da esteira, alarmes de SLO e painel no CloudWatch, "não sei quando deveria saber" no gate | `docs/metricas.md` |
| Testes e evidências | Plano de testes gerado com IA, teste ponta a ponta no navegador em staging e prod | `docs/plano-de-testes.md`, `docs/evidencias/` |

### 11.3 Medições

| Medida | Valor | Fonte |
|---|---|---|
| Acerto por categoria com área (base completa, 216 casos) | 97% a 100% (`outros`: 80%) | execução 48611317733 do agent gate |
| Adversariais | 100% (16 casos) | idem |
| "Não sei" quando a política tinha a resposta | 5,6% (5 de 90) | idem |
| `ERRO` | 0,5% (1 de 216) | idem |
| Custo do gate | amostra ≈ US$ 0,13; base completa US$ 0,53; ≈ US$ 0,003 por atendimento | `docs/metricas.md` |
| CI no PR, p95 | 3,8 min | API do GitHub Actions |
| Merge até staging, p95 | 19,9 min | idem |
| Taxa de falha de deploy | 25% (2 de 8), acima do SLO de 20% | idem |
| Latência em prod, p95 | 0,15 s (páginas e API, sem o SSE) | CloudWatch, 10/12/2026 |
| Disponibilidade em prod | 99,0% na janela medida: 2 respostas 5xx do ALB em 201, na troca de tasks de um deploy | idem |
| Ponta a ponta no navegador | 13/13 em staging e 13/13 em prod | `docs/evidencias/` |

### 11.4 O que os testes automáticos não pegaram

Dois problemas passaram pelos testes unitários, pelo gate e pelo smoke, e só apareceram na jornada real no navegador:

- um erro 500 ao abrir um chamado, porque o `/tmp` não tinha permissão de escrita no Fargate com sistema de arquivos
  somente leitura;
- um 401 do provedor de LLM no ambiente publicado.

Por isso o teste ponta a ponta no navegador entrou no plano de testes, e automatizá-lo é o primeiro próximo passo.

### 11.5 Limitações da fase 3

- O índice vetorial ainda é recalculado quando a task sobe (o artefato no S3 do ADR 006 não foi implementado).
- O canário é por requisição, não por atendimento, e não há HITL forçado na versão nova.
- As versões de prompt, modelo e configuração ainda não ficam gravadas no trace de cada atendimento.
- Sem OpenTelemetry (ADOT) nem métricas de negócio em EMF; os SLOs usam as métricas do ALB.
- O plano B com LocalStack não foi implementado, porque a conta AWS ficou disponível durante todo o projeto.
- Exceções de vulnerabilidade em duas dependências (chromadb e `orjson`), aceitas com justificativa em
  `docs/seguranca/excecoes.md`.
