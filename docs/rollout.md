# Estratégia de rollout

Como uma mudança no agente sai do PR e chega ao cliente, e como ela volta se algo der errado. É a base do documento de entrega (GitOps, rollout e métricas). Decisões: ADR 015 (trunk-based com promoção), ADR 010 (canário com rollback) e ADR 014 (ambientes efêmeros).

## Caminho de uma mudança
```
PR ──► CI (lint, arquitetura, testes, segredos, SAST, imagem, Trivy, SBOM, smoke Ollama)
   └─► agent gate (amostra estratificada, Anthropic + Voyage, piso por categoria e por camada, sem regressão vs. main)
        │   reprovou? merge bloqueado pelo ruleset da main
        ▼
merge na main ──► imagem única no ECR (tag = SHA, por digest, tags imutáveis)
   ├─► staging: terraform apply → seed → canário do ECS (10% por 3 min → 100% → 3 min de prontidão) → smoke
   └─► [aprovação humana no Environment prod] ─► prod: o MESMO digest, mesmo roteiro
```

| Etapa | O que garante | Onde |
|---|---|---|
| Agent gate | Qualidade por categoria e camada (roteamento, recuperação, resposta), sem regressão em relação à baseline da `main`, mesmo que a média melhore | `agent-gate.yml`, `agente/limites.yaml`, `docs/agent-gate.md` |
| Imagem única | O que roda em prod é, byte a byte, o que passou por staging | `cd.yml` (job `imagem`) |
| Staging automático | Toda mudança da `main` roda num ambiente igual a prod antes de qualquer cliente | `implantar.yml` |
| Aprovação de prod | Uma pessoa decide a promoção; sem ela, a esteira nem recebe credencial de prod | Environment `prod` (revisor obrigatório, só `main`) + role OIDC por ambiente |
| Canário + espera | A versão nova recebe 10% do tráfego real antes de receber 100%; a anterior fica pronta para voltar | `infra/ambientes/aplicacao.tf` (`deployment_configuration`) |
| Rollback automático | 5xx da aplicação ou do ALB ≥ 5/min, ou tasks não saudáveis: o ECS volta o tráfego sozinho | `infra/ambientes/alarmes.tf`, circuit breaker |
| Rollback visível | Se o ECS voltou, o job falha e diz para qual versão | `implantar.yml` ("Deploy concluído … e sem rollback") |
| Smoke | `/health/ready`, portal `/help` e `/api/atender` exigindo token, pela URL pública (CloudFront + WAF) | `implantar.yml` |

## Rollback manual
- **Ainda no deploy:** o ECS volta sozinho. Não há o que fazer.
- **Depois do deploy:** fazer *revert* do commit na `main` (PR com revert). A esteira publica a versão anterior pelo mesmo caminho, com gate, staging e aprovação. Como a imagem antiga já existe no ECR com a tag do SHA, ela é reaproveitada sem rebuild.
- **Emergência:** rodar o `cd.yml` à mão a partir de um commit anterior da `main` não é possível, porque o `imagem` só roda na `main` atual. O caminho é sempre o *revert*, que deixa o histórico explicando o que voltou e por quê.

## Evolução (não implementada)
- **Canário *sticky* por atendimento, com HITL forçado na versão nova:** toda resposta do canário passaria por um operador antes de chegar ao cliente. Exige mudança no núcleo (roteamento por atendimento) e aprovação (plano §10, item 7).
- **Shadow:** a versão nova responderia em paralelo, sem chegar ao cliente, para comparar com a atual. Mede sem risco, mas dobra o custo de LLM.
- **Alarmes de negócio no rollback:** taxa de `ERRO` e de escaladas por versão, publicadas pela aplicação (etapa 6).
