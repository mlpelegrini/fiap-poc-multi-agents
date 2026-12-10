# ADR 016 — Segredos da aplicação vindos do GitHub e chave única da Anthropic

- **Status:** Aceito (10/12/2026). Substitui a gravação manual do segredo pelo `.env` (decisão de 09/12/2026) e a federação de identidade da Anthropic no agent gate.
- **Etapa:** 4b (urgente, antes da etapa 5)

## Contexto
- **Segredos dependiam do `.env` local.** O segredo `quantum-<amb>-app` era gravado à mão, pelo `infra/gravar_segredo.py`, a partir do `.env` de quem rodava o comando. O deploy dependia de um arquivo fora do repositório e de uma pessoa com acesso à conta.
- **A chave da aplicação expirou sem que a esteira percebesse.** A chave da Anthropic no segredo foi desativada, e o staging passou a responder 401.
- **Havia dois padrões de credencial para a Anthropic.** O agent gate usava federação de identidade (token OIDC do GitHub). A aplicação usava chave.

## Decisão
1. **Os secrets do GitHub são a fonte única dos segredos da aplicação.**

   | Onde | Secrets |
   |---|---|
   | Repositório | `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` (compartilhados pelo gate e pelos dois ambientes) |
   | Environment `staging` e `prod` | `OPERADOR_USUARIO`, `OPERADOR_SENHA`, `SESSAO_SEGREDO`, `API_ATENDER_TOKEN` |

   O que não é segredo continua em *variables* do GitHub, lidas pelo gate e pelo deploy: os modelos (`ANTHROPIC_LLM_MODEL`, `VOYAGE_EMBEDDING_MODEL`), a região, o bucket e o ECR. O deploy passa os modelos para a task definition pelo Terraform.

   `SESSAO_SEGREDO` (assina o cookie de sessão do `/help` e do `/operador`) e `API_ATENDER_TOKEN` (exigido em `POST /api/atender`) não vêm de fornecedor. São valores aleatórios criados uma vez por ambiente.

   Um secret de mesmo nome no Environment prevalece sobre o do repositório. Isso permite, por exemplo, uma chave da Anthropic própria para prod sem mudar código.
2. **O deploy publica o segredo** (`implantar.yml` → `python -m infra.publicar_segredo <amb>`):
   - monta o JSON a partir das variáveis do job e valida presença e tamanho mínimo;
   - calcula a versão: os 16 primeiros caracteres do SHA-256 do JSON;
   - grava no Secrets Manager só se a versão mudou, comparando com a tag `versao` do segredo.

   A versão vai para a task definition como `SEGREDO_VERSAO`. Quando o segredo muda, o ECS troca as tasks pelo canário (ADR 010), e as novas leem o valor novo.
3. **A esteira grava, mas não lê:** a role ganha `PutSecretValue` e `TagResource`, mas continua sem `GetSecretValue` no segredo da aplicação. Os valores ficam fora do Terraform, então fora do estado também.
4. **Padrão único com a Anthropic:** o agent gate também passa a usar o secret `ANTHROPIC_API_KEY`. A federação deixa de ser usada. O suporte a ela continua no adaptador (`src/adapters/anthropic_federacao.py`) e pode ser removido com a aprovação de uma mudança no núcleo.

## Consequências
- **Para trocar uma chave,** basta atualizar o secret no GitHub e rodar o `cd` (ou fazer um merge). Ninguém precisa de `.env` nem de acesso à conta.
- **A chave da Anthropic volta a ser de longa duração.** Mitigações:
  - ela fica só nos secrets do GitHub (mascarados no log) e no Secrets Manager, nunca no repositório, na imagem ou no estado;
  - rotação documentada no `infra/README.md`.

  A federação nas tasks (outbound identity federation da AWS) fica registrada como evolução.
- **Nada é gerado na esteira.** `SESSAO_SEGREDO` e `API_ATENDER_TOKEN` precisam existir como secrets, senão cada deploy trocaria a sessão e o token da API.
- **PRs de fork não recebem segredos** e já reprovam no gate com a instrução. Nada muda.
