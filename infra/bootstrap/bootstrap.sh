#!/usr/bin/env bash
# Bootstrap da conta AWS (uma vez, por um administrador). Cria o bucket do estado, o provedor OIDC do GitHub,
# as roles da esteira (staging, prod) e o Budget, e depois move o próprio estado para dentro do bucket.
#
#   export AWS_PROFILE=fiap-amai            # perfil SSO de administrador (aws sso login --profile fiap-amai)
#   export TF_VAR_alerta_email=...          # e-mail dos alertas do Budget (não é gravado no repositório)
#   ./infra/bootstrap/bootstrap.sh          # mostra o plano e pede confirmação antes de aplicar
#
# Rodar de novo é seguro: com o estado já no bucket, vira um plan/apply normal.
set -euo pipefail
cd "$(dirname "$0")"

: "${TF_VAR_alerta_email:?defina TF_VAR_alerta_email (e-mail dos alertas do Budget)}"
regiao="${TF_VAR_regiao:-us-east-1}"
conta="$(aws sts get-caller-identity --query Account --output text)"
bucket="quantum-tfstate-${conta}"
backend=(-backend-config="bucket=${bucket}" -backend-config="key=bootstrap/terraform.tfstate"
         -backend-config="region=${regiao}" -backend-config="use_lockfile=true" -backend-config="encrypt=true")

if aws s3api head-bucket --bucket "$bucket" >/dev/null 2>&1; then
  # -reconfigure: o estado já está no bucket; ignora a configuração de backend guardada em .terraform/ por um
  # init anterior (com outros parâmetros), sem migrar nada.
  terraform init -input=false -reconfigure "${backend[@]}"
  terraform apply
  exit 0
fi

echo "Primeira execução: estado local até o bucket existir."
trap 'rm -f local_override.tf' EXIT
printf 'terraform {\n  backend "local" {}\n}\n' > local_override.tf
terraform init -input=false -reconfigure
terraform apply

echo "Migrando o estado para s3://${bucket}/bootstrap/terraform.tfstate"
rm -f local_override.tf
terraform init -input=false -migrate-state -force-copy "${backend[@]}"
rm -f terraform.tfstate terraform.tfstate.backup
terraform output
