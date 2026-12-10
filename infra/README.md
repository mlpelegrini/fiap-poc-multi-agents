# Infraestrutura (Terraform, AWS `us-east-1`)

| Pasta | O que é | Quem aplica |
|---|---|---|
| `bootstrap/` | O que sobrevive ao destroy: estado, OIDC, roles e limites da esteira, service-linked roles, ECR, segredo da aplicação e Budget de US$ 100/mês | Um administrador, uma vez (e a cada ajuste de permissão), à mão |
| `ambientes/` | VPC, NAT, ECS Fargate, ALB interno, RDS, CloudFront (VPC origin) e WAF, por ambiente; efêmeros, destruídos todo dia às 23h | A esteira (`cd.yml`/`destroy.yml`; `infra.yml` só faz o plano), pela role OIDC |

Decisões: [ADR 002](../docs/adr/002-conta-regiao-ambientes.md) (conta, região e isolamento), [ADR 013](../docs/adr/013-oidc-github-aws.md) (OIDC e permissões por extenso) e [ADR 014](../docs/adr/014-ambientes-efemeros.md) (ambientes efêmeros). Inventário: [docs/infra-inventario.md](../docs/infra-inventario.md).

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

Custo: ≈ US$ 1 por mês (os dois segredos, o ECR e o S3). Os dois primeiros Budgets da conta não são cobrados.

## 2. Ligar o GitHub à conta
Saídas do bootstrap → configuração do GitHub (nada disso é segredo):

| Saída | Onde | Nome |
|---|---|---|
| `roles_esteira.staging` | Environment `staging` → variable | `AWS_ROLE_ARN` |
| `roles_esteira.prod` | Environment `prod` → variable | `AWS_ROLE_ARN` |
| `bucket_estado` | Repositório → variable | `TF_STATE_BUCKET` |
| `repositorio_imagens` | Repositório → variable | `ECR_REPOSITORIO` |

O Environment `prod` tem aprovação manual (required reviewers) e só aceita deploy da `main`.

O valor dos segredos `quantum-<amb>-app` vem dos **secrets do GitHub** e é publicado pelo deploy (ADR 016). Nenhum arquivo local participa:

| Onde (Settings → Secrets and variables → Actions) | Secret |
|---|---|
| Repositório | `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` (também usados pelo agent gate) |
| Environment `staging` e Environment `prod` | `OPERADOR_USUARIO`, `OPERADOR_SENHA` (≥ 8), `SESSAO_SEGREDO` (≥ 16), `API_ATENDER_TOKEN` (≥ 32) |

Os modelos não são segredo: ficam nas *variables* do repositório `ANTHROPIC_LLM_MODEL` e `VOYAGE_EMBEDDING_MODEL`, e o deploy as leva para a task definition. `SESSAO_SEGREDO` (assina o cookie de sessão) e `API_ATENDER_TOKEN` (token do `POST /api/atender`) são valores aleatórios da própria aplicação, criados uma vez por ambiente.

Gerar os valores aleatórios direto no GitHub, sem que apareçam na tela:

```bash
R=mlpelegrini/fiap-poc-multi-agents
for amb in staging prod; do
  for s in SESSAO_SEGREDO API_ATENDER_TOKEN; do
    python -c "import secrets; print(secrets.token_urlsafe(32))" | gh secret set "$s" --env "$amb" -R "$R"
  done
done
gh secret set ANTHROPIC_API_KEY -R "$R"          # pede o valor no terminal (não vai para o histórico)
gh secret set OPERADOR_SENHA --env staging -R "$R"
```

**Trocar uma chave:** atualize o secret e rode Actions → **cd** → *Run workflow*. O deploy grava o segredo novo, e o ECS troca as tasks pelo canário. Para ler o token da API depois, com acesso à conta: `aws secretsmanager get-secret-value --secret-id quantum-staging-app --query SecretString --output text`.

## 3. Ligar, acompanhar e desligar um ambiente
| Quero | Como |
|---|---|
| Ver o que um PR muda na infraestrutura | Automático: o `infra.yml` publica o `terraform plan` do staging no resumo do job do PR |
| Ligar o staging (ou publicar a `main`) | Merge na `main`, ou Actions → **cd** → *Run workflow* na `main`. Leva de 15 a 25 minutos; a URL aparece no resumo e no Environment `staging` |
| Manter ligado além das 23h | Variable do repositório `MANTER_LIGADO_ATE_STAGING=AAAA-MM-DD` |
| Desligar agora | Actions → **destroy** → *Run workflow*, ambiente `staging`, confirmação `staging` |
| Desligamento automático | Todo dia às 23h de Brasília (`destroy.yml`), se não houver `MANTER_LIGADO_ATE_STAGING` vigente |

## Permissões da esteira
Toda action é escrita por extenso (ADR 013). Se o `apply` da esteira falhar com `AccessDenied`, acrescente a action no grupo certo de `bootstrap/politicas_esteira.tf` e reaplique o bootstrap. Antes do PR:

```bash
python -m infra.verificar_politicas                     # nenhuma action com curinga (também roda no CI)
AWS_PROFILE=fiap-amai python -m infra.verificar_politicas --access-analyzer   # as actions existem
```

## 4. O que sobrevive ao `destroy.yml`
O bootstrap: o bucket do estado (`prevent_destroy`), o provedor OIDC, as roles, o ECR, os segredos e o Budget. Para remover tudo ao fim da disciplina, depois de destruir os ambientes:

1. Trazer o estado do bootstrap para local: em `infra/bootstrap/`, criar um `local_override.tf` com `terraform { backend "local" {} }` (ignorado pelo git) e rodar `terraform init -migrate-state -force-copy`.
2. Em `estado.tf`, sem versionar a alteração: trocar `prevent_destroy = true` por `false` e acrescentar `force_destroy = true` ao bucket.
3. Rodar `terraform apply -target=aws_s3_bucket.estado`, que grava o `force_destroy`, e depois `terraform destroy`.

## Verificação no CI
- "Segredos, dependências e SAST": `terraform fmt -check`, `terraform validate` e o Trivy em modo IaC (HIGH/CRITICAL) em `infra/`.
- "Lint, arquitetura e testes": `tests/unit/test_politicas_iam.py` reprova action com curinga e `NotAction`.
