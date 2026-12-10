# ADR 008 — GitOps: configuração do multiagente por ambiente, versionada no Git e aplicada pelo deploy

- **Status:** Aceito (10/12/2026)
- **Etapa:** 5

## Contexto
- O PDF pede um repositório GitOps que versione, para staging e prod, qual versão de prompt e modelo está ativa em cada subagente, os parâmetros de decodificação e as feature flags (`gitops/staging/agents.yaml` e `gitops/prod/agents.yaml`).
- Até aqui, o modelo vinha de *variables* do GitHub (`ANTHROPIC_LLM_MODEL`, `VOYAGE_EMBEDDING_MODEL`). Elas valiam para os dois ambientes e para o gate ao mesmo tempo, e não deixavam histórico revisável.
- Os prompts estão no código (`src/application/`), dentro da imagem. Externalizá-los mexe no núcleo (plano, item 8 ⚠️).
- Staging e prod recebem a mesma imagem (trunk-based, ADR 015), então o prompt de prod não pode ser diferente do da imagem.

## Decisão
1. **Um arquivo por ambiente**, `gitops/<amb>/agents.yaml`, com:
   - **modelo:** provedor, LLM e embeddings;
   - **prompts:** versão do pacote de prompts e lista dos arquivos que o compõem. A versão é o hash dos arquivos: os 16 primeiros hex do SHA-256 dos SHA-256 de cada arquivo, com finais de linha LF;
   - **decodificação:** `max_tokens`, e `temperature` nulo, que significa o padrão do provedor (não é enviado);
   - **recuperação:** `k` e similaridade mínima;
   - **flags:** `multiagente_ativado` e `hitl_escalada_ativo`. São propostas: a aplicação ainda não as lê, e o validador só aceita o valor que o sistema de hoje honra.
2. **Validação no CI** (`python -m infra.gitops validar`, Pydantic, chaves extras recusadas):
   - os dois arquivos precisam ser válidos;
   - o hash dos prompts do código precisa bater com o de `gitops/staging`. Quem muda um prompt atualiza `prompts.versao` em staging no mesmo PR, e a mudança fica visível no diff.
3. **Aplicação pelo deploy, sem passo manual:**
   - o Terraform (`infra/ambientes/gitops.tf`) lê o arquivo do ambiente;
   - leva modelo, decodificação e recuperação para a task definition como variáveis de ambiente;
   - grava a configuração no SSM Parameter Store (`/quantum/<amb>/agents`) como registro auditável da configuração ativa.

   Mudar o arquivo cria uma revisão da task definition, e o ECS troca as tasks pelo canário com rollback por alarme (ADR 010). Uma mudança de configuração tem o mesmo rollout de uma imagem nova.
4. **Trava de versão no deploy:** o Terraform recalcula o hash dos prompts e recusa o apply (precondition) se o código não estiver na versão declarada no arquivo do ambiente. Na prática:
   - **staging** segue o código, porque o CI obriga;
   - **prod** só recebe um pacote de prompts novo quando um PR atualiza `gitops/prod/agents.yaml`. Antes disso, a promoção para prod falha com a instrução, e o prod continua na versão anterior.

   A promoção de prompt para prod passa a ser uma mudança revisada no Git, além da aprovação no Environment `prod`.
5. **O gate avalia a configuração de staging:** o `agent-gate.yml` lê `gitops/staging/agents.yaml` (`python -m infra.gitops env staging`) em vez das *variables*. Um PR que muda só o `agents.yaml` de staging também dispara o gate.
6. **O SSM é o destino, não a fonte:** a aplicação lê a configuração das variáveis da task, no startup. Uma leitura periódica do SSM em runtime evitaria trocar as tasks, mas tiraria a mudança de configuração do canário com rollback.

## Consequências
- O histórico de quem mudou o quê em cada ambiente é o `git log gitops/`, e o valor ativo pode ser conferido no SSM e na task definition (`PROMPTS_VERSAO`, `GITOPS_VERSAO`).
- As *variables* `ANTHROPIC_LLM_MODEL` e `VOYAGE_EMBEDDING_MODEL` deixam de ser usadas e podem ser apagadas.
- Mudar qualquer linha dos arquivos de prompt muda a versão, mesmo sem mudar o texto do prompt. É conservador: força revisão e gate.
- A esteira já tinha permissão de escrita em `/quantum/<amb>/*` no SSM (bootstrap), então nada muda no IAM.

## Próximos passos (exigem mudança no núcleo, com aprovação)
- Prompts em arquivos próprios (`prompts/*.md`), para o hash cobrir só o texto dos prompts.
- Versões no trace de cada atendimento (prompt, modelo, parâmetros, `GITOPS_VERSAO`).
- Ligar as flags: `hitl_escalada_ativo` para um canário com HITL forçado e `multiagente_ativado` para um modo monoagente de contingência.
- Modelo por papel (classificador, subagentes, compositor), se a avaliação justificar.
