# Inventário da infraestrutura (AWS `us-east-1`)

Tudo o que o Terraform cria, por pilha. É atualizado no mesmo PR que muda a infraestrutura.
Legenda de "Sobrevive": **sim** = fica no bootstrap e não é apagado pelo `destroy.yml` (ADR 014); **não** = recriado a cada ligar/desligar.

## Bootstrap (`infra/bootstrap`, aplicado por um administrador)

| Recurso | Nome | Para quê | Custo/mês | Sobrevive | ADR |
|---|---|---|---|---|---|
| S3 bucket (versionado, SSE-S3, só TLS, lock nativo) | `quantum-tfstate-<conta>` | Estado do Terraform (`bootstrap/`, `staging/`, `prod/`) | centavos | sim | 002 |
| Provedor OIDC do IAM | `token.actions.githubusercontent.com` | GitHub Actions troca o token OIDC por credencial temporária | 0 | sim | 013 |
| IAM role ×2 | `quantum-github-staging`, `quantum-github-prod` | Role da esteira de cada GitHub Environment | 0 | sim | 013 |
| IAM policy ×16 | `quantum-github-<amb>-{rede, computacao, balanceador, observabilidade, banco, armazenamento, borda, iam}` | Permissões da esteira, actions por extenso | 0 | sim | 013 |
| IAM policy ×2 | `quantum-limite-<amb>` | Limite de permissões obrigatório das roles criadas pela esteira | 0 | sim | 013 |
| Service-linked roles ×5 | ECS, ELB, RDS, Application Auto Scaling, CloudFront VPC origin | Exigidas pelos serviços; criadas pelo admin para a esteira não precisar de `iam:CreateServiceLinkedRole` | 0 | sim | 013 |
| ECR (tags imutáveis, scan no push, 30 imagens) | `quantum/app` | Imagem única promovida de staging para prod | ≈ 0,10 | sim | 014 |
| Secrets Manager ×2 (só o recipiente) | `quantum-staging-app`, `quantum-prod-app` | Chaves da aplicação; valor gravado à mão | 0,80 | sim | 014 |
| AWS Budget | `quantum-mensal` | US$ 100/mês; alertas em 50/80/100% real e 100% previsto | 0 | sim | 002 |

## Ambientes (`infra/ambientes`, etapa 3b)
A preencher na etapa 3b: VPC, sub-redes, NAT, ALB, ECS, RDS, CloudFront, WAF, logs e alarmes.
