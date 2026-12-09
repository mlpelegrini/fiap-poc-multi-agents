# Limite de permissões (permissions boundary) de toda role que a esteira criar no ambiente (task, execução,
# infraestrutura do ECS). A esteira só cria role com este limite e não consegue alterá-lo, então nenhuma role
# do ambiente passa do que está listado aqui, por mais ampla que seja a política que a esteira anexar.
locals {
  limite = {
    for amb in var.ambientes : amb => [
      {
        sid       = "PuxarImagem"
        actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
        resources = [aws_ecr_repository.app.arn]
      },
      {
        sid       = "TokenDoECR" # a API não aceita restrição por recurso
        actions   = ["ecr:GetAuthorizationToken"]
        resources = ["*"]
      },
      {
        sid       = "Logs"
        actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        resources = ["arn:${local.particao}:logs:${local.regiao}:${local.conta}:log-group:/quantum/${amb}/*"]
      },
      {
        sid     = "SegredosDoAmbiente"
        actions = ["secretsmanager:GetSecretValue"]
        resources = [
          "${aws_secretsmanager_secret.app[amb].arn}",
          "arn:${local.particao}:secretsmanager:${local.regiao}:${local.conta}:secret:rds!db-*",
        ]
      },
      {
        sid       = "ParametrosDoAmbiente"
        actions   = ["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"]
        resources = ["arn:${local.particao}:ssm:${local.regiao}:${local.conta}:parameter/quantum/${amb}/*"]
      },
      {
        sid     = "ArtefatosDoAmbiente"
        actions = ["s3:GetObject", "s3:ListBucket"]
        resources = [
          "arn:${local.particao}:s3:::quantum-${amb}-*",
          "arn:${local.particao}:s3:::quantum-${amb}-*/*",
        ]
      },
      {
        sid       = "Metricas" # PutMetricData não aceita recurso; o namespace é restrito na condição
        actions   = ["cloudwatch:PutMetricData"]
        resources = ["*"]
        condicao  = { test = "StringEquals", variable = "cloudwatch:namespace", values = ["Quantum/${amb}"] }
      },
      {
        sid       = "Rastreamento" # X-Ray (ADOT, etapa 6): sem restrição por recurso na API
        actions   = ["xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"]
        resources = ["*"]
      },
      {
        sid = "BlueGreenDoECS" # role de infraestrutura do ECS troca o tráfego entre os target groups
        actions = [
          "elasticloadbalancing:ModifyListener", "elasticloadbalancing:ModifyRule",
          "elasticloadbalancing:RegisterTargets", "elasticloadbalancing:DeregisterTargets",
        ]
        resources = [
          "arn:${local.particao}:elasticloadbalancing:${local.regiao}:${local.conta}:listener/app/quantum-${amb}-*/*/*",
          "arn:${local.particao}:elasticloadbalancing:${local.regiao}:${local.conta}:listener-rule/app/quantum-${amb}-*/*/*/*",
          "arn:${local.particao}:elasticloadbalancing:${local.regiao}:${local.conta}:targetgroup/quantum-${amb}-*/*",
        ]
      },
      {
        sid = "LeituraDoBalanceador" # Describe* do ELB não aceita restrição por recurso
        actions = [
          "elasticloadbalancing:DescribeListeners", "elasticloadbalancing:DescribeRules",
          "elasticloadbalancing:DescribeTargetGroups", "elasticloadbalancing:DescribeTargetHealth",
          "elasticloadbalancing:DescribeLoadBalancers",
        ]
        resources = ["*"]
      },
    ]
  }
}

data "aws_iam_policy_document" "limite" {
  for_each = var.ambientes

  dynamic "statement" {
    for_each = local.limite[each.value]
    content {
      sid       = statement.value.sid
      actions   = statement.value.actions
      resources = statement.value.resources
      condition {
        test     = local.so_na_regiao.test
        variable = local.so_na_regiao.variable
        values   = local.so_na_regiao.values
      }
      dynamic "condition" {
        for_each = try([statement.value.condicao], [])
        content {
          test     = condition.value.test
          variable = condition.value.variable
          values   = condition.value.values
        }
      }
    }
  }
}

resource "aws_iam_policy" "limite" {
  for_each = var.ambientes

  name        = "quantum-limite-${each.value}"
  description = "Limite de permissões das roles criadas pela esteira em ${each.value}"
  policy      = data.aws_iam_policy_document.limite[each.value].json
}
