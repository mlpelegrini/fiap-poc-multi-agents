# Infraestrutura (Terraform, AWS `us-east-1`)

| Pasta | O que é | Quem aplica |
|---|---|---|
| `bootstrap/` | Bucket do estado, provedor OIDC do GitHub, roles da esteira (`quantum-github-staging`, `quantum-github-prod`) e Budget de US$ 100/mês | Um administrador, uma vez, à mão |
| `ambientes/` *(etapa 3b)* | VPC, ECS Fargate, ALB, RDS, ECR, segredos, por ambiente | A esteira (`infra.yml`), pela role OIDC |

Decisões: [ADR 002](../docs/adr/002-conta-regiao-ambientes.md) (conta, região e isolamento) e [ADR 013](../docs/adr/013-oidc-github-aws.md) (OIDC).

## 1. Bootstrap (uma vez)
Pré-requisitos: AWS CLI v2, Terraform ≥ 1.10 e um perfil SSO de administrador da conta.

```bash
aws sso login --profile fiap-amai
export AWS_PROFILE=fiap-amai
export TF_VAR_alerta_email='seu-email@dominio'   # alertas do Budget; não fica no repositório
./infra/bootstrap/bootstrap.sh                   # mostra o plano e pede "yes"
```

Na primeira execução o estado começa local e, depois do `apply`, é migrado para `s3://quantum-tfstate-<conta>/bootstrap/terraform.tfstate`. Rodar de novo é um `plan`/`apply` normal.
A AWS manda um e-mail de confirmação da inscrição nos alertas do Budget.

Custo: centavos por mês. Os dois primeiros Budgets da conta não são cobrados.

## 2. Ligar o GitHub à conta
Saídas do bootstrap → configuração do GitHub (nada disso é segredo):

| Saída | Onde | Nome |
|---|---|---|
| `roles_esteira.staging` | Environment `staging` → variable | `AWS_ROLE_ARN` |
| `roles_esteira.prod` | Environment `prod` → variable | `AWS_ROLE_ARN` |
| `bucket_estado` | Repositório → variable | `TF_STATE_BUCKET` |

O Environment `prod` tem aprovação manual (required reviewers) e só aceita deploy da `main`.

## 3. O que sobrevive ao `destroy.yml`
O bootstrap: o bucket do estado (`prevent_destroy`), o provedor OIDC, as roles e o Budget. Para remover tudo ao fim da disciplina, depois de destruir os ambientes:

1. Trazer o estado do bootstrap para local: em `infra/bootstrap/`, criar um `local_override.tf` com `terraform { backend "local" {} }` (ignorado pelo git) e rodar `terraform init -migrate-state -force-copy`.
2. Em `estado.tf`, sem versionar a alteração: trocar `prevent_destroy = true` por `false` e acrescentar `force_destroy = true` ao bucket.
3. Rodar `terraform apply -target=aws_s3_bucket.estado`, que grava o `force_destroy`, e depois `terraform destroy`.

## Verificação no CI
O job "Segredos, dependências e SAST" roda `terraform fmt -check`, `terraform validate` e o Trivy em modo IaC (configuração HIGH/CRITICAL) em `infra/`.
