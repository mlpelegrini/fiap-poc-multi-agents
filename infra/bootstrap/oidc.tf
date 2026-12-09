# GitHub Actions assume uma role por ambiente via OIDC: nenhuma chave de acesso da AWS no GitHub.
# A confiança exige o sub exato do GitHub Environment (environment:<amb>), então só jobs que declaram
# `environment: <amb>` entram, e as regras do Environment (aprovação manual em prod) valem antes do token.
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

locals {
  power_user = "arn:${data.aws_partition.atual.partition}:iam::aws:policy/PowerUserAccess"
  conta      = data.aws_caller_identity.atual.account_id
  arn_iam    = "arn:${data.aws_partition.atual.partition}:iam::${local.conta}"
  servicos_globais = [
    "iam:*", "sts:*", "budgets:*", "ce:*", "cloudfront:*", "route53:*", "wafv2:*", "support:*",
    "organizations:Describe*", "account:Get*", "health:*", "pricing:*", "tag:*",
  ]
}

# PowerUserAccess cobre os serviços da aplicação (VPC, ECS, ECR, ALB, RDS, S3, Secrets, SSM, Logs, CloudWatch,
# WAF, CloudFront) e não dá IAM. O IAM vem da política abaixo, só para os nomes do próprio ambiente.
resource "aws_iam_role_policy_attachment" "power_user" {
  for_each   = var.ambientes
  role       = aws_iam_role.esteira[each.value].name
  policy_arn = local.power_user
}

data "aws_iam_policy_document" "esteira" {
  for_each = var.ambientes

  # Roles do ambiente (task, execução, etc.) só com o limite de permissões = PowerUserAccess: a esteira não
  # consegue criar uma role mais poderosa que ela mesma (sem escalada de privilégio via IAM).
  statement {
    sid = "CriaRolesDoAmbienteComLimite"
    actions = [
      "iam:CreateRole", "iam:PutRolePolicy", "iam:AttachRolePolicy", "iam:DetachRolePolicy",
      "iam:DeleteRolePolicy", "iam:PutRolePermissionsBoundary",
    ]
    resources = ["${local.arn_iam}:role/quantum-${each.value}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [local.power_user]
    }
  }

  statement {
    sid = "MantemRolesDoAmbiente"
    actions = [
      "iam:DeleteRole", "iam:UpdateRole", "iam:UpdateRoleDescription", "iam:UpdateAssumeRolePolicy",
      "iam:TagRole", "iam:UntagRole",
    ]
    resources = ["${local.arn_iam}:role/quantum-${each.value}-*"]
  }

  statement {
    sid = "PoliticasGerenciadasDoAmbiente"
    actions = [
      "iam:CreatePolicy", "iam:DeletePolicy", "iam:CreatePolicyVersion", "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion", "iam:TagPolicy", "iam:UntagPolicy",
    ]
    resources = ["${local.arn_iam}:policy/quantum-${each.value}-*"]
  }

  statement {
    sid       = "PassaRolesDoAmbienteParaOECS"
    actions   = ["iam:PassRole"]
    resources = ["${local.arn_iam}:role/quantum-${each.value}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["ecs-tasks.amazonaws.com", "ecs.amazonaws.com"]
    }
  }

  statement {
    sid       = "LeituraDoIAM"
    actions   = ["iam:Get*", "iam:List*"]
    resources = ["*"]
  }

  # Fora de us-east-1, nada (exceto serviços globais). Evita recurso esquecido em outra região.
  statement {
    sid         = "SoNaRegiaoDoProjeto"
    effect      = "Deny"
    not_actions = local.servicos_globais
    resources   = ["*"]
    condition {
      test     = "StringNotEquals"
      variable = "aws:RequestedRegion"
      values   = [var.regiao]
    }
  }

  # O que o bootstrap criou fica fora do alcance da esteira: Budget, provedor OIDC e as próprias roles.
  statement {
    sid    = "NaoMexeNoBootstrap"
    effect = "Deny"
    actions = [
      "budgets:ModifyBudget", "budgets:DeleteBudgetAction", "budgets:UpdateBudgetAction",
      "budgets:CreateBudgetAction", "budgets:ExecuteBudgetAction",
      "iam:DeleteOpenIDConnectProvider", "iam:UpdateOpenIDConnectProviderThumbprint",
      "iam:AddClientIDToOpenIDConnectProvider", "iam:RemoveClientIDFromOpenIDConnectProvider",
      "iam:DeleteRolePermissionsBoundary",
    ]
    resources = ["*"]
  }

  statement {
    sid         = "NaoAlteraAsRolesDaEsteira"
    effect      = "Deny"
    not_actions = ["iam:Get*", "iam:List*"]
    resources   = ["${local.arn_iam}:role/quantum-github-*"]
  }
}

resource "aws_iam_role_policy" "esteira" {
  for_each = var.ambientes
  name     = "quantum-github-${each.value}-iam"
  role     = aws_iam_role.esteira[each.value].id
  policy   = data.aws_iam_policy_document.esteira[each.value].json
}
