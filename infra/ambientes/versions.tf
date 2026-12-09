# Um ambiente (staging ou prod) da Quantum Commerce: rede, banco, aplicação no ECS e borda (CloudFront + WAF).
# Aplicado só pela esteira (cd.yml / destroy.yml), com a role OIDC do ambiente. O mesmo código serve aos dois
# ambientes; o que muda está em <ambiente>.tfvars e na chave do estado (<ambiente>/terraform.tfstate).
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
  }

  # bucket, key e region vêm de -backend-config no init (workflows).
  backend "s3" {}
}

provider "aws" {
  region = var.regiao

  # A tag ambiente é condição das permissões de remoção da esteira (infra/bootstrap/politicas_esteira.tf).
  default_tags {
    tags = {
      projeto     = "quantum-commerce"
      ambiente    = var.ambiente
      gerenciado  = "terraform"
      repositorio = "mlpelegrini/fiap-poc-multi-agents"
    }
  }
}

data "aws_caller_identity" "atual" {}
data "aws_partition" "atual" {}

locals {
  nome     = "quantum-${var.ambiente}"
  conta    = data.aws_caller_identity.atual.account_id
  particao = data.aws_partition.atual.partition
}
