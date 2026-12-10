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

## Ambientes (`infra/ambientes`, aplicado pela esteira; efêmeros, ADR 014)
Um conjunto por ambiente (`<amb>` = `staging` ou `prod`), todos com a tag `ambiente=<amb>`. Não sobrevivem ao destroy. Custos por hora com o ambiente ligado.

| Recurso | Nome | Para quê | Custo/h | ADR |
|---|---|---|---|---|
| VPC, 2 sub-redes públicas, 2 privadas, tabelas de rota, internet gateway | `quantum-<amb>-vpc` (10.10/16 staging, 10.20/16 prod) | Rede isolada do ambiente | 0 | 012 |
| NAT Gateway + Elastic IP | `quantum-<amb>-nat` | Saída das tasks (Anthropic, Voyage, ECR, Secrets, Logs) | ≈ 0,05 | 012 |
| Endpoint gateway do S3 | `quantum-<amb>-s3` | Camadas da imagem sem passar pelo NAT | 0 | 012 |
| Grupos de segurança ×3 | `quantum-<amb>-{alb,app,banco}` | CloudFront → ALB → tasks → RDS | 0 | 012 |
| RDS PostgreSQL 17 `db.t4g.micro`, 20 GB gp3, TLS obrigatório | `quantum-<amb>-db` | Atendimentos, eventos do SSE, trace | ≈ 0,019 | 004 |
| Snapshot final do RDS (só prod, a cada destroy) | `quantum-prod-db-final-<data>` | Guardar os dados de prod entre ligações | ≈ 2/mês por snapshot | 014 |
| Segredo da senha do RDS (gerado pelo RDS) | `rds!db-…` | Senha do banco, nunca no Terraform | incluso | 004 |
| CloudWatch Logs | `/quantum/<amb>/app` (7 dias) | Logs da aplicação e da seed | por uso | 011 |
| IAM role (limite `quantum-limite-<amb>`) | `quantum-<amb>-execucao` | ECS puxa a imagem, grava logs, lê os dois segredos | 0 | 013 |
| IAM role (limite `quantum-limite-<amb>`) | `quantum-<amb>-ecs-infra` | ECS troca os pesos da regra do ALB e registra as tasks durante o canário | 0 | 010 |
| ECS cluster, task definition, serviço (Fargate 0,5 vCPU/1 GB, 1 task) | `quantum-<amb>-{cluster,app}` | Aplicação | ≈ 0,025 | 003 |
| ALB interno + 2 target groups (azul/verde) + listener :80 + regra de produção | `quantum-<amb>-{alb,azul,verde}` | Balanceamento, health check e troca de tráfego do canário | ≈ 0,03 | 003, 010 |
| CloudWatch alarms ×2 | `quantum-<amb>-5xx-{aplicacao,alb}` | Rollback automático do deploy | 0,20/mês | 010 |
| CloudFront VPC origin + distribuição | `quantum-<amb>-alb` | HTTPS público (`*.cloudfront.net`) até o ALB privado | camada grátis | 003 |
| WAF (CommonRuleSet, KnownBadInputs, rate limit por IP) | `quantum-<amb>-waf` | Proteção e limite de custo do LLM | ≈ 0,011 | 003 |
| **Total por ambiente ligado** | | | **≈ 0,14/h (≈ 3,30/dia)** | 014 |
