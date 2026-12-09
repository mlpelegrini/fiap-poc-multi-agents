# GitHub Actions assume uma role por ambiente via OIDC: nenhuma chave de acesso da AWS no GitHub.
# A confiança exige o sub exato do GitHub Environment (environment:<amb>), então só jobs que declaram
# `environment: <amb>` entram, e as regras do Environment (aprovação manual em prod) valem antes do token.
# As permissões ficam em politicas_esteira.tf (todas as actions por extenso, nenhuma com curinga).
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]
  # Sem thumbprint_list: a AWS valida o certificado do GitHub pela própria cadeia de CAs confiáveis.
}

data "aws_iam_policy_document" "confianca" {
  for_each = var.ambientes

  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]
    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["${var.github_sub_prefixo}:environment:${each.value}"]
    }
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:repository"
      values   = [var.github_repositorio]
    }
  }
}

resource "aws_iam_role" "esteira" {
  for_each = var.ambientes

  name                 = "quantum-github-${each.value}"
  description          = "Esteira do GitHub Actions (environment ${each.value}) para ${var.github_repositorio}"
  assume_role_policy   = data.aws_iam_policy_document.confianca[each.value].json
  max_session_duration = 3600
}
