# Bootstrap da conta: o que precisa existir ANTES da esteira e sobreviver ao destroy dos ambientes
# (bucket do estado, provedor OIDC do GitHub, uma role por ambiente e o Budget). Aplicado uma vez, à mão,
# com um perfil de administrador (SSO). Passo a passo em infra/README.md.
terraform {
  required_version = ">= 1.10" # use_lockfile (lock nativo no S3, sem DynamoDB)

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # Configuração parcial: bucket e região vêm de -backend-config no init (bootstrap.sh). Na primeira execução,
  # antes de o bucket existir, o bootstrap.sh usa um local_override.tf com backend local e depois migra o estado.
  backend "s3" {}
}

provider "aws" {
  region = var.regiao

  default_tags {
    tags = {
      projeto     = "quantum-commerce"
      componente  = "bootstrap"
      gerenciado  = "terraform"
      repositorio = "mlpelegrini/fiap-poc-multi-agents"
    }
  }
}

data "aws_caller_identity" "atual" {}
data "aws_partition" "atual" {}
