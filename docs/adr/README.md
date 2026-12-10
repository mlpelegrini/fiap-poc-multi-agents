# Registros de decisão de arquitetura (ADRs) — fase 3

Cada ADR é curto e tem sempre as mesmas seções: **Contexto**, **Opções**, **Decisão**, **Consequências** e **Custo estimado**.
Um ADR aceito não é editado. Se a decisão mudar, escreve-se um ADR novo que o substitui, e o antigo recebe o status `Substituído por NNN`.

| Nº | Título | Status |
|---|---|---|
| [001](001-repositorio.md) | Evoluir o `fiap-amai` com a estrutura do template | Aceito |
| [002](002-conta-regiao-ambientes.md) | Conta, região e isolamento dos ambientes | Aceito |
| [003](003-ecs-fargate-alb-cloudfront.md) | ECS Fargate atrás de ALB interno, publicado pelo CloudFront (VPC origin) com WAF | Aceito |
| 004 | Persistência em RDS PostgreSQL | Proposto (etapa 1) |
| 005 | SSE entre tasks | Proposto (etapa 1) |
| 006 | Índice vetorial como artefato no S3 | Proposto (etapa 3) |
| 007 | Provedores de modelo (Anthropic + Voyage), Bedrock e AgentCore | Proposto (etapa 2) |
| [008](008-gitops.md) | GitOps: `gitops/<amb>/agents.yaml` aplicado pelo deploy (task definition + SSM), trava de versão dos prompts | Aceito |
| 009 | LLM do agent gate | Proposto (etapa 2) |
| [010](010-rollout.md) | Rollout: promoção com aprovação e canário nativo do ECS com rollback por alarme | Aceito |
| 011 | Observabilidade: book de métricas (`docs/metricas.md`), SLOs no CloudWatch; ADOT e EMF ficam como próximo passo | Parcial (etapa 6) |
| [012](012-rede-nat-endpoints.md) | Rede: VPC por ambiente, um NAT Gateway, sem endpoints de interface | Aceito |
| [013](013-oidc-github-aws.md) | Acesso da esteira à AWS por OIDC, uma role por GitHub Environment, actions por extenso | Aceito |
| [014](014-ambientes-efemeros.md) | Ambientes efêmeros com desligamento diário | Aceito |
| [015](015-trunk-based-promocao.md) | Trunk-based com promoção por aprovação | Aceito |
| [016](016-segredos-do-github.md) | Segredos da aplicação vindos do GitHub e chave única da Anthropic | Aceito |
