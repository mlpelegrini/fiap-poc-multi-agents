locals {
  particao = data.aws_partition.atual.partition
  conta    = data.aws_caller_identity.atual.account_id
  regiao   = var.regiao

  arn_iam = "arn:${local.particao}:iam::${local.conta}"

  # Condição repetida em toda permissão: nada fora da região do projeto. Serviços globais (IAM, CloudFront,
  # WAF de CloudFront) também respondem como us-east-1, então a mesma condição vale para eles.
  so_na_regiao = {
    test     = "StringEquals"
    variable = "aws:RequestedRegion"
    values   = [var.regiao]
  }
}
