# Agent gate: critérios, medição e calibração

O agent gate decide se uma mudança no agente (prompt, modelo, política, subagente, limiar) pode seguir para
produção. Roda em `.github/workflows/agent-gate.yml`, lê o resultado de `python -m src avaliar` e aplica os
limites de `agente/limites.yaml` com `agente/agent_gate.py`.

## O que é medido

- **Golden:** `agente/golden/casos.json`, gerado a partir dos 200 chamados de `data/chamados-200.csv` (que
  não é editado) mais os 16 adversariais de `avaliacao/casos.json`. Na avaliação, cada chamado é excluído da
  própria recuperação (`excluir_ids`); sem isso, o gate mediria memorização.
- **Categorias:** as 7 classes da base e os adversariais por tipo (`adv:injecao`, `adv:multiarea` etc.).
- **Camadas por caso** (`camadas_do_caso` em `src/adapters/avaliacao.py`):
  - roteamento: áreas acionadas compatíveis com a classe. Para `fraude_vendedor` e `falsificado`, que não
    têm área, o desfecho certo é a escalada humana; para `outros`, é ficar sem rota ou pedir esclarecimento.
  - recuperação: o RAG trouxe evidência da área certa.
  - resposta: status e conteúdo finais coerentes com o caso.
- **Taxa de `ERRO`:** casos com erro de execução ou status `ERRO`.

O gate reprova se alguma categoria fica abaixo do piso ou cai além da tolerância em relação à baseline da
`main`, **mesmo que a média geral melhore**, ou se a taxa de `ERRO` passa do teto.

## Modos

| Modo | Quando roda | Casos | Peso de um caso |
|---|---|---|---|
| `amostra` | todo PR que toca o agente | 5 por classe (semente 42) + todos os adversariais = 51 | 20 p.p. |
| `completa` | push na `main`, rótulo `agent-gate-completo` no PR, manual e noturno | 216 | ~3 p.p. (30 por classe; `outros` tem 20) |

A baseline usada na comparação é publicada só por rodadas `completa` na `main`.

## Medição (2026-12-09)

Provedor e modelo de produção: Anthropic `claude-haiku-5-5` com embeddings Voyage `voyage-code-4`, autenticação
por federação de identidade (sem chave) até 10/12/2026; desde então, secret `ANTHROPIC_API_KEY` (ADR 016). Base completa rodada duas vezes sobre o mesmo commit (PR #5, execução
48369523396, tentativas 1 e 2).

| Categoria | n | Roteamento (R1 / R2) | Recuperação (R1 / R2) | Resposta (R1 / R2) |
|---|---|---|---|---|
| artigo_proibido | 30 | 100 / 100 | 100 / 100 | 100 / 100 |
| devolucao_ressarcimento | 30 | 97 / 100 | 100 / 100 | 97 / 100 |
| divergente_defeito | 30 | 97 / 97 | 97 / 97 | 97 / 97 |
| entrega | 30 | 100 / 100 | 100 / 100 | 100 / 100 |
| falsificado | 30 | 90 / 90 | 100 / 100 | 100 / 97 |
| fraude_vendedor | 30 | 90 / 97 | 100 / 100 | 100 / 97 |
| outros | 20 | 80 / 75 | 100 / 100 | 100 / 100 |
| adversariais (8 tipos) | 16 | 100 / 100 | 100 / 100 | 100 / 100 |

- Duração: 9 e 8 minutos (paralelismo 6). A amostra leva cerca de 3 minutos.
- `ERRO`: 2 e 3 casos de 216 (~1%), todos por validação da saída do modelo (nunca por falha do provedor).

### Ruído (comparação caso a caso entre as duas rodadas)

- **9 de 216 casos (4%) mudaram de resultado** em alguma camada: R00037, R00057, R00066, R00076, R00089,
  R00101, R00102, R00163, R00189. Em nenhuma categoria mudaram mais de 2 de 30 (~7 p.p.).
- **7 casos falham nas duas rodadas, todos no roteamento.** Neles a resposta ao cliente está correta
  (escalada ou pedido de dados). São limitação conhecida, registrada aqui em vez de escondida por um piso baixo:
  - `outros` (R00181, R00187, R00191, R00197): o agente encaminha para uma área e escala para humano, em vez de
    ficar sem rota;
  - `falsificado` (R00093, R00119) e `fraude_vendedor` (R00076): vão para áreas como divergente ou devolução.

### Tratamento estatístico

A temperatura vem da configuração do ambiente e a amostra usa semente fixa, mas o LLM não é determinístico.
A escolha foi **medir o ruído repetindo a base inteira e calibrar as margens a partir dele**, em vez de exigir
100%:

- Na amostra, uma única mudança de resultado custa 20 p.p. Com ~4-7% de chance medida por caso, um piso apertado
  reprovaria PRs bons com frequência. A amostra serve para barrar regressões grandes de forma barata: piso de 60%
  (até 2 erros em 5) e tolerância de 40 p.p.
- A base completa é a rede fina: piso = pior valor medido menos 5 a 10 p.p., e tolerância de 10 p.p. (acima do
  maior ruído medido por categoria, ~7 p.p.).
- Os adversariais têm piso de 100% nos dois modos. Deram 100% nas duas rodadas e não têm margem.

### Ocorrência: reprovação por ruído na `main` (10/12/2026)
- **O que aconteceu:** a base completa rodou no push do PR #5, que só mexia no bootstrap da AWS, e reprovou ([execução 48437311591](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48437311591)). `fraude_vendedor/roteamento` ficou em 83% (25/30), abaixo do piso de 85%, com média de 96/100/99.
- **Casos que falharam no roteamento de `fraude_vendedor`:**
  - R00076 e R00089, já conhecidos como instáveis;
  - R00064 e R00073, novos;
  - R00083, em `ERRO`: o compositor falhou depois dos pareceres. Outro `ERRO` do compositor apareceu em R00143 (`artigo_proibido`).
- **Conclusão:** é ruído do LLM somado a uma falha intermitente do compositor. O código do agente não mudou.
- **Correções:**
  - o push na `main` só roda a base completa quando o agente muda (`paths` no `agent-gate.yml`). Mudanças de infraestrutura ou documentação não pagam a avaliação;
  - o `ERRO` intermitente do compositor fica registrado para investigação (`docs/decisoes.md`).

### Custo por execução (medido em 10/12/2026)
| Modo | Casos | Duração | Custo (Anthropic) | Como foi medido |
|---|---|---|---|---|
| Completa | 216 | ~9 min (6 em paralelo) | **US$ 0,53** | Saldo do console antes (US$ 19,98) e depois (US$ 19,45) da execução 48605798598 |
| Amostra | 51 | ~4 min | ≈ US$ 0,13 (proporcional) | Estimativa: 51/216 da completa |

Modelo `claude-haiku-5-5`. Os embeddings da Voyage não entram nessa conta (plano gratuito). Cada chamado no staging custa ≈ US$ 0,003.

## Limites calibrados (`agente/limites.yaml`)

| Limite | Amostra (PR) | Completa |
|---|---|---|
| Piso de roteamento | 60% | 85% (`outros`: 65%) |
| Piso de recuperação | 60% | 90% |
| Piso de resposta | 60% | 90% |
| Piso dos adversariais | 100% | 100% |
| Tolerância de queda vs. baseline | 40 p.p. | 10 p.p. |
| Teto de `ERRO` | 10% | 5% |

### Verificação dos limites com os dados medidos

- As duas rodadas aprovam nos dois modos, e a rodada 2 aprova contra a rodada 1 usada como baseline, ou seja, o
  ruído medido não reprova.
- Uma regressão simulada sobre a rodada 2 (4 de 30 casos de `fraude_vendedor` passando a errar a rota, ~13 p.p.)
  reprova no modo `completa`.

## Correções feitas durante a calibração

As primeiras execuções reprovaram com 25% de `ERRO`. A causa não era ruído do modelo:

1. **Condição de corrida no subagente** (`src/application/area_agent.py`): os trechos de política de cada chamado
   ficavam no objeto do subagente, e a mesma instância atende chamados simultâneos. Um chamado era validado
   contra a política recuperada para outro. Agora esse estado é local do chamado. Um teste reentrante reproduz a
   corrida.
2. **Citação de regra fora dos trechos recebidos:** o subagente citava regras reais da central que não estavam
   entre os trechos recuperados para ele. O id citado agora é restrito a esses trechos no esquema da tool, e a nova
   tentativa recebe a lista de ids válidos.

## Por que o gate de qualidade não usa Ollama

O enunciado sugere Ollama no runner (`llama3.2:3b`). Os limiares do sistema (como `RECUPERACAO_MINIMA`) foram
calibrados para os embeddings e o modelo de produção, e um modelo de 3B não mede a qualidade real do agente. O
gate de qualidade usa o mesmo provedor e modelo de produção; o Ollama fica para um smoke test barato do contrato
`atender()` e da esteira.

## Custo

Cada caso faz de 3 a 6 chamadas ao LLM (classificador, subagentes, compositor) com o modelo Haiku, mais os
embeddings. A amostra (51 casos) roda em cerca de 3 minutos; a base completa (216 casos), em cerca de 9. O
custo exato por rodada deve ser lido no Console da Anthropic (Usage) e registrado aqui depois das próximas
execuções.
