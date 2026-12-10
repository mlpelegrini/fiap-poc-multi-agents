# Prompt 01 — plano de testes unitários e de contrato

- **Ferramenta:** Claude Code (Claude Opus 5.5), com acesso ao repositório.
- **Executado em:** 10/12/2026.
- **Resultado:** seção 1 de [`docs/plano-de-testes.md`](../../plano-de-testes.md).

Os testes foram escritos ao longo das fases, com TDD, a partir do o prompt de trabalho da fase 3 (privado: os prompts de trabalho ficam fora do repositório público, decisão de 09/12/2026 em `docs/decisoes.md`) e dos prompts das fases anteriores. Este prompt consolida o plano e confere a cobertura contra o código atual.

---

```text
Você é um engenheiro de qualidade revisando o sistema multiagente da Quantum Commerce (Python, arquitetura
hexagonal: src/domain, src/application, src/ports, src/adapters, src/bootstrap.py como raiz de composição).

Gere o plano de testes UNITÁRIOS e de CONTRATO, que rodam sem chave de API e sem rede em todo PR (ci.yml).

1. Leia tests/unit, tests/contract, tests/fakes e o pyproject.toml (import-linter) antes de propor algo.
   Não invente testes que não existem: para cada item do plano, aponte o arquivo de teste que já o cobre
   ou marque como lacuna.
2. Organize por camada e diga o que cada uma precisa garantir:
   - domínio: regras puras (status, áreas, lacunas, limiares), sem I/O;
   - aplicação: classificador, subagentes, compositor, agente de atendimento, HITL, com LLM falso
     (respostas e tool calls roteirizadas), incluindo o caminho de erro e a nova tentativa;
   - portas: um teste de contrato por porta (LLM, embeddings, retriever, repositórios, eventos, trace)
     que TODO adaptador precisa passar (SQLite e Postgres, memória e real);
   - adaptadores de entrada: web (rotas, sessão, CSRF, SSE), API /api/atender, CLI;
   - infraestrutura como código e esteira: políticas IAM sem curinga, segredo publicado sem aparecer em
     log, GitOps validado, configuração do container.
3. Para cada camada: objetivo, critério de aceite, como rodar, e o que NÃO é responsabilidade dela
   (por exemplo, qualidade da resposta do LLM fica no eval, não no unitário).
4. Inclua as invariantes que não podem quebrar: o CSV original da base (SHA-256), nenhum segredo em
   repr/log, nenhum vazamento entre clientes ou atendimentos, status honesto (ERRO/pendente) quando o
   provedor falha, contratos de arquitetura do import-linter.
5. Termine com as lacunas encontradas e uma recomendação priorizada.

Responda em português do Brasil, em Markdown, com tabelas.
```
