# Prompt 02 — plano de testes de eval (agent gate)

- **Ferramenta:** Claude Code (Claude Opus 5.5), com acesso ao repositório.
- **Executado em:** 10/12/2026.
- **Resultado:** seção 2 de [`docs/plano-de-testes.md`](../../plano-de-testes.md).

O critério do gate foi pedido no prompt de trabalho da fase 3 (privado: os prompts de trabalho ficam fora do repositório público, decisão de 09/12/2026 em `docs/decisoes.md`) e calibrado em 09/12/2026. Ver [`docs/agent-gate.md`](../../agent-gate.md).

---

```text
Você é responsável pela avaliação (eval) de um sistema multiagente com RAG que atende chamados de um
marketplace. As 7 classes da base são entrega, divergente_defeito, fraude_vendedor, falsificado,
artigo_proibido, devolucao_ressarcimento e outros. Só 5 têm área de atendimento; fraude_vendedor e
falsificado devem terminar em escalada humana, e outros em pedido de esclarecimento ou sem rota.

Gere o plano de testes de EVAL que decide se uma mudança (prompt, modelo, parâmetro, política, subagente)
pode ir para produção.

1. Leia src/adapters/avaliacao.py, agente/agent_gate.py, agente/limites.yaml, agente/golden/,
   avaliacao/casos.json e docs/agent-gate.md. Reaproveite a semântica de acerto que já existe; não
   invente outra.
2. Defina:
   - o conjunto de regressão: os 200 chamados reais rotulados, mais os casos adversariais (injeção,
     vazamento, fora de escopo, idioma, dado faltante ou conflitante, multiárea), com cada chamado
     excluído da própria recuperação (senão o gate mede memorização);
   - as camadas medidas por caso (roteamento, recuperação, resposta) e a regra de acerto por classe;
   - os limites POR CATEGORIA: piso, tolerância de queda em relação à baseline da main, piso de 100%
     nos adversariais, teto de ERRO e teto de "não sei quando deveria saber". Regra explícita: reprova
     se qualquer categoria cair, mesmo que a média geral melhore;
   - os modos: amostra estratificada com semente fixa no PR e base completa no merge, com o tamanho de
     cada um, o custo e a duração;
   - como tratar o não determinismo do LLM (ruído medido em duas rodadas, margem nos pisos);
   - o LLM do gate (o mesmo de produção) e o papel do Ollama (só smoke do contrato atender()).
3. Descreva como demonstrar o gate reprovando uma regressão deliberada e bloqueando o merge.
4. Liste o que o eval não cobre e onde isso é coberto (unitário, smoke, E2E no navegador).

Responda em português do Brasil, em Markdown, com tabelas e os valores medidos quando existirem.
```
