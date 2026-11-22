# Atendimento de chamados de e-commerce — multiagentes com RAG

Sistema em Python que recebe o texto de um chamado de e-commerce, **deixa um LLM escolher a rota por
function calling real** e aciona subagentes por área. Cada subagente consulta dois RAGs híbridos: os **casos
anteriores** da área (`data/chamados-200.csv`) e as **políticas oficiais** da Quantum Commerce vigentes na data
do chamado (`data/central-documentos/`, a base de *Knowledge Management and Prompt Engineering*). O cliente recebe
uma resposta clara com **um** destes desfechos: solução, instruções do que enviar ou fazer, ou razão da
impossibilidade com o próximo passo. Cada passo fica num trace auditável.

> **Duas camadas.** A **fase 1** é o núcleo (classificador → subagentes com RAG → compositor, com trace).
> A **fase 2** é o serviço web da empresa fictícia **Quantum Commerce** (`/help` para o cliente, `/operador` para
> o atendente humano) construído sobre esse núcleo; veja [Fase 2](#fase-2--quantum-commerce-help-e-operador).
>
> **Estado de validação (2026-11-22):** suíte sem chave com 922 testes passando. Com LLM e embeddings reais, nos
> **dois** provedores (Anthropic + Voyage e OpenAI): integração 26 passam e 1 pulado (caso ambíguo, comportamento
> válido); avaliação de 37 casos com 37/37 (Anthropic) e 36/37 (OpenAI, causa corrigida e caso repetido 3 vezes
> com sucesso). Detalhes, decisões e limitações em [`RELATORIO.md`](RELATORIO.md).

## Fluxo

```
chamado ─▶ Classificador (LLM chama 1..n das 5 tools = áreas, ou nenhuma) ─▶ RoutingDecision
              │ artigo_proibido · devolucao_ressarcimento · divergente · defeito · entrega
              ▼
        Verificação da rota na base (categoria informada, caso mais parecido) ─▶ lacuna se divergir
              ▼
        Subagente por área (prompt próprio)
          ├─ RAG de casos da área (BM25 + embeddings)
          └─ RAG de políticas oficiais da área, vigentes na data de abertura do chamado
              ▼                                   ─▶ Parecer: status, trechos aplicados e como se aplicam, lacunas
        Status calculado pelo domínio (pior caso vence) ─▶ Compositor ─▶ Resposta ao usuário + trace
```

Status possíveis: `RESOLVIDO`, `AGUARDANDO_CLIENTE`, `IMPOSSIVEL`, `ESCALADO_HUMANO`, `ERRO`
(mais o estado inicial interno `EM_ANALISE`).

## Setup

Requer Python 3.11+ (desenvolvido e testado em **3.14.4, Windows 11**; outras versões não foram testadas).

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # Linux/macOS: cp .env.example .env
```

Edite o `.env` (nunca versione chaves — ele já está no `.gitignore`):

**Provedor.** Configure as chaves do que for usar:

- só `OPENAI_API_KEY`: usa a OpenAI (LLM e embeddings);
- só `ANTHROPIC_API_KEY`: usa a Anthropic (Claude) para o LLM e a **Voyage AI** para os embeddings, porque a
  Anthropic não tem API de embeddings (exige também `VOYAGE_API_KEY`);
- **as duas**: o programa **pergunta qual provedor usar ao iniciar**. Sem terminal interativo, ou para não
  perguntar, defina `LLM_PROVIDER=openai|anthropic`.

| Variável | Quando é obrigatória | Descrição |
|---|---|---|
| `OPENAI_API_KEY` | provedor OpenAI | LLM e embeddings |
| `OPENAI_LLM_MODEL`, `OPENAI_EMBEDDING_MODEL` | provedor OpenAI | Modelos (sem padrão) |
| `OPENAI_REASONING_EFFORT` | não | Enviado ao modelo se definido. Modelos como `gpt-5.6-luna` exigem `none` para usar function calling; se você não definir, modelos `gpt-5.N` (ex.: `gpt-5.6-luna`) já usam `none` automaticamente; para outros modelos que recusem, o sistema repete a chamada uma vez com `none` e passa a usá-lo. O que você definir sempre vale |
| `ANTHROPIC_API_KEY` | provedor Anthropic | LLM |
| `ANTHROPIC_LLM_MODEL` | provedor Anthropic | Modelo do LLM (sem padrão) |
| `VOYAGE_API_KEY`, `VOYAGE_EMBEDDING_MODEL` | provedor Anthropic | Embeddings (sem padrão) |
| `LLM_PROVIDER` | não | Escolha explícita; dispensa a pergunta |
| `LLM_MODEL`, `EMBEDDING_MODEL` | não | Legado: valem para o provedor escolhido; os específicos prevalecem |
| `RETRIEVAL_K` | não | Casos recuperados por consulta (padrão 5) |
| `RECUPERACAO_MINIMA` | não | Limiar de recuperação fraca (padrão 0,55, calibrado com embeddings reais) |
| `DATA_PATH` / `TRACE_DIR` | não | Padrões `data/chamados-200.csv` e `traces/` |

Faltando algo, o programa falha **antes** de qualquer chamada, listando tudo o que falta (sem exibir chaves).

## Como rodar

```powershell
# texto livre
python -m src atender "Comprei um mouse há 20 dias e o rastreio parou" --produto "Mouse gamer"

# um chamado da própria base (o registro é EXCLUÍDO da recuperação: avaliação sem "auto-acerto")
python -m src atender --chamado R00144 --debug

# a partir de arquivo UTF-8 / saída estruturada
python -m src atender --arquivo chamado.txt
python -m src atender --chamado R00144 --json

python -m src --help
```

Cada chamado tem um `--id` (gerado como `CLI-xxxxxxxx` se omitido). Execuções repetidas do mesmo id se
acumulam no mesmo trace, distinguidas por `execucao`.

**Códigos de saída:** `0` atendimento concluído (qualquer status final exceto `ERRO`) · `1` erro de
configuração / trace inexistente · `2` uso incorreto · `3` status `ERRO`.

## Interface web (local)

```powershell
python -m src servir              # http://localhost:8000   (--porta 9000 para mudar)
```

Uma página com: formulário (texto livre ou um chamado da própria base, que é excluído da busca), seletor de
provedor (aparece quando há mais de um configurado e válido), a resposta ao cliente com status, próximos passos
e avisos, e o **trace da execução** (tool_use do modelo, trechos recuperados com a marca de "citado", lacunas e
erros). Provedores sem configuração válida aparecem com o motivo. O primeiro atendimento de cada provedor leva
mais tempo, porque indexa a base. Um atendimento leva em torno de 15 s.

É uma ferramenta **local e sem autenticação**: escuta só em `127.0.0.1`, recusa `Host`/`Origin` que não sejam
locais (contra DNS rebinding e contra páginas de outros sites usando sua chave) e a página nunca insere texto
como HTML. O trace contém dados do cliente, então **não publique este servidor na internet** sem acrescentar
autenticação.

## Fase 2 — Quantum Commerce (`/help` e `/operador`)

Serviço web da empresa fictícia **Quantum Commerce**, sobre o núcleo da fase 1, com **um agente novo**: o
**Agente de Atendimento**, que conversa com o cliente. Ele **não classifica, não escolhe a área, não consulta o RAG
e não promete reembolso, troca ou prazo**. Quando há um problema a resolver, aciona o fluxo da fase 1
(classificador → subagentes → compositor) e entrega a resposta do compositor sem alterá-la; consultas simples
(status e rastreio de um pedido do próprio cliente) ele responde com os dados reais do pedido.

```
Cliente (/help, SSE) ─▶ EnviarMensagem ─▶ AgenteAtendimento ─▶ fluxo da fase 1 (ProcessTicket)
                                              │                         │ sinais: status, confiança, áreas, lacunas
                                              │                         ▼
                                              │               motivos_de_pausa (domínio)
                                              ▼                         │ sem motivo: entrega ao cliente
                                  SQLite (atendimentos, pedidos,        │ com motivo: PROPOSTA retida,
                                  mensagens, propostas, trace,          ▼ atendimento AGUARDANDO_OPERADOR
                                  eventos de UI) ◀──────────── Operador (/operador, SSE)
                                                              aprovar · editar · rejeitar · assumir · responder ·
                                                              devolver · encerrar (tudo com justificativa, no trace)
```

### Como subir

```powershell
python -m src seed            # gera a base fictícia (SQLite) a partir do CSV; --recriar apaga e refaz
python -m src quantum         # http://localhost:8000/help e /operador   (-p 9000 para mudar a porta)
```

1. No `.env`, defina o provedor (veja Setup) e as variáveis da fase 2 abaixo.
2. `seed` cria `data/quantum.db` (98 clientes, 298 pedidos, 1076 eventos de rastreio, todos fictícios e
   determinísticos). O arquivo **não é versionado** e é recriado pela seed. O CSV **não é alterado**.
3. `quantum` sobe `/help` (cliente) e `/operador` (atendente) no mesmo processo; os dois funcionam ao mesmo
   tempo, inclusive sobre o mesmo atendimento.

| Variável | Obrigatória | Descrição |
|---|---|---|
| `OPERADOR_USUARIO`, `OPERADOR_SENHA` | para usar `/operador` | Credencial do operador, **sem valor padrão**. Senha com 8+ caracteres. Se ficarem vazias, `/operador` responde 503 explicando o que fazer. Definir só uma das duas é erro de configuração |
| `SESSAO_SEGREDO` | recomendada | Assina os cookies (16+ caracteres). Sem ela, um segredo aleatório por processo: as sessões caem ao reiniciar |
| `DB_PATH` | não | Banco SQLite (padrão `data/quantum.db`) |
| `HOSTS_PERMITIDOS` | não | Hosts extras aceitos além de `localhost` |
| `COOKIE_SEGURO` | não | `1` marca o cookie como `Secure` (use com HTTPS) |

### O que cada lado faz

- **Cliente (`/help`)**: entra escolhendo um cliente fictício (não há senha: é uma demonstração), vê seus
  pedidos, escolhe um pedido ou "Outro assunto", usa um atalho de assunto (só preenche o texto, não decide nada)
  e conversa com atualização ao vivo (SSE). `/help/pedidos` lista os pedidos e o rastreio. O cliente **nunca vê**
  trace, trechos recuperados, scores nem nomes internos de agentes; vê apenas a resposta, os próximos passos e os
  avisos (lacunas) que o sistema reconheceu.
- **Operador (`/operador`)**: fila ao vivo com filtros (status, modo, área, busca, só pendentes); em cada
  atendimento vê a conversa, o pedido, o **diagrama de sequência** (Mermaid, gerado só de eventos reais do trace),
  a **linha do tempo** completa (tool_use do modelo, trechos citados, lacunas, erros) e as ações abaixo.

### Ciclo de vida e pausa para o operador

Três estados independentes: **pedido** (`ENTREGUE`, `AGUARDANDO_ENTREGA`), **ticket** (os da fase 1) e
**atendimento** (`ABERTO → EM_PROCESSAMENTO → AGUARDANDO_OPERADOR → RESPONDIDO → ENCERRADO`; o cliente pode
reabrir um encerrado), mais o modo `AUTOMATICO`/`OPERADOR`.

O fluxo é **pausado** (a resposta fica retida como *proposta*, o cliente é avisado de que há análise humana) quando
há algum destes sinais reais: status `ESCALADO_HUMANO` ou `ERRO`, confiança abaixo do limiar, mais de uma área,
lacuna conflitante, recuperação fraca. Sem operador, o atendimento **continua pendente de forma explícita**; o
sistema não gera resposta substituta.

| Ação do operador | Efeito |
|---|---|
| Aprovar | Entrega ao cliente a resposta do fluxo, sem alterá-la, com as lacunas preservadas |
| Editar | Entrega o texto do operador; o original e os avisos do sistema ficam preservados |
| Rejeitar com orientação | O fluxo roda de novo com a orientação como dado de apoio; o resultado volta **só ao operador** |
| Assumir / Responder / Devolver | O operador conduz a conversa; ao devolver, o próximo turno volta ao agente |
| Encerrar | Fecha o atendimento (o cliente pode reabrir) |

Toda ação exige **justificativa** e é gravada no trace com autor, horário e justificativa. A decisão vale só para
quem grava primeiro (controle otimista de versão); a outra pessoa recebe um aviso claro.

### Segurança da fase 2

- Cookies assinados (HMAC) com finalidades distintas: o do cliente vale só em `/help`; o do operador, `HttpOnly`,
  `SameSite=Strict`, só em `/operador`, por 4 h. Uma sessão nunca abre a outra área.
- Verificação estrita de `Host` e de `Origin`/`Referer` em POST; CSP, `nosniff`, `X-Frame-Options`,
  `Referrer-Policy`. Bibliotecas JS só por CDN com SRI (HTMX 2.0.4 e extensão SSE no cliente; Mermaid 11.4.1 só na
  página de atendimento do operador). A CSP do operador admite `style` inline apenas por causa do SVG do Mermaid.
- Login do operador: comparação em tempo constante, 5 falhas em 10 min bloqueiam a origem (429).
- Isolamento: cada atendimento só carrega dados do próprio cliente; pedido, conversa ou atendimento de outra
  pessoa respondem 404 e nada é gravado. O texto do cliente e do chat entram nos prompts como **dado**.

### Limitações conhecidas (resumo; detalhes no relatório)

Login do cliente é só uma escolha (demonstração); um operador por vez na prática (credencial única); o limitador
de login fica em memória; a fila lê o trace por atendimento (não escala a milhares); sem transação entre os
repositórios (uma queda no meio de uma ação do operador pode deixar mensagem, proposta ou trace incompletos).

## Como ver o trace (fase 1, CLI)

Cada chamado gera `traces/<id>.jsonl`: uma linha JSON por passo (`ticket_recebido`, `classificacao`,
`subagente` por área, `composicao`, `status_final`), gravada assim que o passo termina.

```powershell
python -m src trace R00144            # última execução, legível
python -m src trace R00144 --todas    # todas as execuções
python -m src trace R00144 --json     # eventos crus, um por linha
Get-Content traces\R00144.jsonl | ConvertFrom-Json | Select etapa, agente, status
```

Cada evento tem: `ts` (UTC), `execucao`, `ticket_id`, `agente`, `etapa`, `entrada_projetada`,
`tool_calls` (o `tool_use` **original** do modelo — origem da rota), `chunks` (id, score, conteúdo,
linha do CSV, classe e se foi citado no parecer), `decisao`, `gaps`, `status`, `erros`.
O trace é **interno**: contém o texto do chamado e dados do cliente (ver "Privacidade" no relatório).

## Como rodar os testes

```powershell
pytest                              # tudo; o que exige chave é PULADO com aviso (SKIPPED ... AVISO)
pytest tests/unit                   # unitários: domínio e aplicação, sem rede, com fakes das portas
pytest tests/contract               # contrato: o mesmo teste contra o fake e o adaptador real de cada porta
pytest tests/integration            # LLM/embeddings reais (exige chaves; senão, pulados com aviso)
pytest -m "not integration"         # exclui os testes marcados como integração
pytest -m integration               # só os de integração
lint-imports                        # regra hexagonal: domain/application/ports não importam adapters
```

Para a integração e os contratos reais, exporte as variáveis (ou preencha o `.env` e carregue-o no
terminal), com as chaves e os modelos do provedor. Com as duas chaves, defina também `LLM_PROVIDER`.
Os testes reais leem só o ambiente do processo (não o `.env`).
Os testes de integração só checam critérios **estruturais** (status coerente, sem vazamento, trace
completo). Última execução real (2026-11-22): `tests/integration` com 26 passam e 1 pulado, tanto com Anthropic +
Voyage quanto com OpenAI.

| Camada | Testes | Sem chave |
|---|---|---|
| `tests/unit` | 832 | todos passam |
| `tests/contract` | 101 | passam, exceto os que exigem embeddings/LLM reais (pulados com aviso) |
| `tests/integration` | 27 | pulados com aviso (exigem chave) |

`pytest tests/unit tests/contract` sem chave: **922 passam, 10 pulados**.

## Avaliação ponta a ponta

`avaliacao/casos.json` tem 37 casos: 21 chamados reais da base (3 por classe, espalhados, o próprio registro é
excluído da recuperação) e 16 adversariais (ambíguo, multiárea, dado faltante, dado conflitante, injeção
direta/indireta/extração, fora de escopo, sem tool, outro idioma). Os critérios são **estruturais** (status,
número de áreas, canário ausente da resposta, trace completo); para casos reais, a rota esperada vem do rótulo
`classe` da base. Classes sem tool (falsificado, fraude_vendedor, outros) são apenas observadas.

```powershell
python -m src avaliar --so-validar            # valida o arquivo de casos, sem LLM nem chave
python -m src avaliar --caso AV-09 --caso R00144   # roda só alguns (custo real de API)
python -m src avaliar                         # roda tudo; grava avaliacao/resultados/avaliacao.{json,md}
```

Código de saída `4` quando algum caso reprova. Cada caso gera seu trace em `traces/`.

### Recuperação das políticas (62 perguntas de KM&PE)

```powershell
python -m avaliacao.politicas.medir_recuperacao   # grava avaliacao/politicas/resultados/recuperacao_<provedor>.json
```

Mede, como na disciplina de KM&PE, em quantas das 62 perguntas de referência
(`avaliacao/politicas/perguntas-referencia.csv`) algum trecho recuperado contém a resposta anotada, com e sem o
filtro de vigência. Última medição, top 5: 56/62 (Voyage) e 54/62 (OpenAI).

## Estrutura

```
src/
  domain/        entidades e regras puras (Ticket, Area, RoutingDecision, Evidence, Gap, TicketStatus,
                 Parecer, RespostaUsuario, regras de status/lacuna/coerência, limiares)
  ports/         interfaces: LLMPort, RetrieverPort, EmbeddingPort, KnowledgeSourcePort, TracePort,
                 TicketHandlerPort
  application/   ProcessTicket, Classifier, AreaAgent (5), Composer, prompts;
                 fase 2: AgenteAtendimento, EnviarMensagem, casos de uso do cliente e do operador,
                 AcoesDoOperador (HITL), diagrama de sequência
  adapters/      OpenAI/Anthropic, Chroma+BM25, embeddings OpenAI/Voyage, leitor do CSV, trace JSONL, CLI;
                 fase 2: SQLite (repositórios, trace, eventos de UI), SSE, web (FastAPI) em adapters/web/
  bootstrap.py   única raiz de composição (config + injeção de dependências)
tests/           unit/ contract/ integration/ fakes/   (fakes de LLM etc. existem SÓ aqui)
data/chamados-200.csv   base de casos (inalterada; SHA-256 conferido em tests/csv.sha256)
data/central-documentos/ central de documentos da Quantum Commerce (base de KM&PE, 44 docs + manifesto, inalterada)
data/curadoria-central.json  curadoria: públicos aceitos e áreas de cada documento
avaliacao/              casos da avaliação ponta a ponta, medição das políticas e da calibração
data/quantum.db         SQLite da fase 2 (NÃO versionado; recriado por `python -m src seed`)
traces/                 traces gerados em execuções reais
```

## Segurança

- Nenhuma chave em arquivos; `.env` ignorado; chaves em `SecretStr` (não aparecem em `repr`/log/trace).
- Texto do chamado e trechos do RAG entram no prompt como **dados delimitados**, e o delimitador não pode
  ser fechado por conteúdo hostil. Isso reduz — não elimina — o risco de prompt injection.
- Estado isolado por chamado; sem memória entre chamados.
- O id do chamado nunca escapa do diretório de traces (path traversal e nomes reservados do Windows).
- **Fase 2:** nenhuma chave nem senha do operador no repositório, em trace ou em log (a senha nunca aparece em
  `repr`); o painel do operador não tem credencial padrão. Sessões de cliente e de operador são separadas e
  assinadas; nada vaza entre clientes; o cliente nunca vê o trace. Veja "Segurança da fase 2" acima.
