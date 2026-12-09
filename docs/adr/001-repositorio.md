# ADR 001 — Evoluir o `fiap-amai` com a estrutura do template

- **Status:** Aceito (08/12/2026)
- **Etapa:** 0

## Contexto
O enunciado da disciplina Deploy and CI/CD pede um repositório criado a partir do template `aie-devops-labs`. A entrega pede ainda a URL de um repositório com a esteira de CI/CD rodando e o agente publicado.
O template traz um agente mínimo (roteador, RAG e especialista), um golden dataset de 36 casos, o `agent_gate.py`, o `limites.yaml` e workflows de outras aulas (classificador, Lambda, Azure, Argo CD).
O sistema que vai para a nuvem é o do `fiap-amai`: arquitetura hexagonal, 906 testes de unidade e de contrato, contratos do `import-linter` e o histórico das fases 1 e 2.

## Opções
- **(a) Criar o repositório a partir do template e trazer o código do `fiap-amai`.** É o mais fiel à letra do enunciado. Em troca, o histórico das fases 1 e 2 fica em outro repositório, os workflows e o código das outras aulas viram ruído a remover, e a migração de ~900 testes e da configuração do projeto tem risco sem ganho funcional.
- **(b) Evoluir o `fiap-amai` trazendo a estrutura do template.** Mantém o histórico e os testes no lugar. Do template entram só os arquivos que a esteira usa, nos caminhos que ele define.

## Decisão
Seguimos a opção **(b)**.
- Os arquivos do template entram num commit próprio, sem alteração, que cita a origem (`mlpelegrini/aie-devops-labs@50aaafc`, cópia de `guilherme-argentino/aie-devops-labs`). As adaptações vêm em commits seguintes, para o diff mostrar o que mudou em relação ao template.
- Os caminhos do template ficam como estão: `agente/agent_gate.py`, `agente/limites.yaml`, `agente/golden/chamados.csv`, `agente/baseline.json` e `agente/tests/`.
- Os nomes citados nas instruções da fase 3 que o template não tem (`agente/atender.py`, `demonstrar_regressao.sh`, `front/app.py`) também são criados. O `agente/atendimento.py` do template passa a ser um reexport de `agente/atender.py`, para quem procurar qualquer um dos dois.
- O agente mínimo do template (`atendimento.py` original, `llm.py`, `prompts/`, `politicas/`) **não** é importado. O sistema multiagente do `fiap-amai` o substitui por trás do mesmo contrato `atender()`.

## Consequências
- O repositório entregue é o `github.com/mlpelegrini/fiap-poc-multi-agents` (público), criado em 09/12/2026 a partir do `fiap-amai` (privado) com o histórico filtrado; ver `docs/decisoes.md`. O `ENTREGA.md` explica a origem dos arquivos do template.
- Plano de contingência: se a coordenação exigir um repositório criado com o "Use this template", o histórico do `fiap-amai` é enviado para esse repositório no fim. São cerca de uma hora de trabalho, e a esteira não muda.
- O golden, a baseline e os limites importados descrevem o agente mínimo. Até a etapa 2 eles não refletem o sistema real e não podem ser usados como critério.

## Custo estimado
Nenhum custo de nuvem.
