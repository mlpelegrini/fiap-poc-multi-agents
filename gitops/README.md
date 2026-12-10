# GitOps: configuração do multiagente por ambiente

Decisão e motivos: [ADR 008](../docs/adr/008-gitops.md).

```
gitops/
├── staging/agents.yaml   # o que roda em staging (e o que o agent gate avalia)
└── prod/agents.yaml      # o que roda em prod
```

Cada `agents.yaml` declara:
- **modelo:** provedor, LLM e embeddings;
- **prompts:** a versão do pacote de prompts (hash dos arquivos) e a lista desses arquivos;
- **decodificação:** `temperature`, `max_tokens`;
- **recuperação:** `k`, similaridade mínima;
- **flags:** propostas, ainda não lidas pela aplicação.

## Como uma mudança chega a cada ambiente
| Quero… | Faço | O que acontece |
|---|---|---|
| Trocar modelo ou parâmetro em staging | PR alterando `gitops/staging/agents.yaml` | O CI valida, o agent gate avalia a configuração nova e o merge implanta em staging (canário) |
| Mudar um prompt | PR com o código e `prompts.versao` de staging atualizado (`python -m infra.gitops hash`) | Sem atualizar staging, o CI recusa o PR. Com staging atualizado, o gate avalia e o merge implanta em staging |
| Levar o prompt novo para prod | PR atualizando `prompts.versao` em `gitops/prod/agents.yaml` | Antes desse PR, o deploy de prod recusa o apply e prod fica na versão anterior. Depois, a promoção segue com aprovação no Environment `prod` |
| Trocar modelo ou parâmetro em prod | PR alterando `gitops/prod/agents.yaml` | Merge implanta em staging (sem mudança) e em prod depois da aprovação |

O deploy grava a configuração ativa no SSM (`/quantum/<amb>/agents`) e na task definition (`PROMPTS_VERSAO`, `GITOPS_VERSAO`). Para conferir o que está no ar:

```bash
aws ssm get-parameter --name /quantum/prod/agents --query Parameter.Value --output text | jq
```

## Comandos
```bash
python -m infra.gitops validar        # o mesmo do CI
python -m infra.gitops hash           # versão dos prompts do código atual
python -m infra.gitops env staging    # variáveis que a task (e o gate) recebem
```
