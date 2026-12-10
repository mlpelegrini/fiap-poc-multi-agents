# Permissões das roles da esteira, por ambiente e por grupo de serviço (uma política gerenciada por grupo, para
# caber no limite de 6.144 caracteres por política). Regras (decisão de 09/12/2026):
#   - toda action escrita por extenso: nenhuma com curinga, nem "*" nem prefixo como "ec2:Describe*";
#   - Resource "*" só onde a API da AWS não aceita restrição por recurso (criações do EC2, Describe/List);
#     nos demais, o ARN tem o prefixo do ambiente (quantum-<amb>-, /quantum/<amb>/);
#   - toda permissão exige aws:RequestedRegion = us-east-1;
#   - remoções no EC2 e no CloudFront exigem a tag ambiente = <amb> no recurso (default_tags dos ambientes).
# Uma action que falte aparece como AccessDenied no apply da esteira: o ajuste é um PR aqui, aplicado por um
# administrador com o bootstrap.sh.
locals {
  arn_regional = { for s in ["ec2", "ecs", "elasticloadbalancing", "rds", "logs", "cloudwatch", "ssm", "secretsmanager", "wafv2"] :
  s => "arn:${local.particao}:${s}:${local.regiao}:${local.conta}" }

  tag_do_ambiente = { for amb in var.ambientes : amb => {
    test     = "StringEquals"
    variable = "aws:ResourceTag/ambiente"
    values   = [amb]
  } }

  criacoes_ec2 = [
    "CreateVpc", "CreateSubnet", "CreateInternetGateway", "CreateNatGateway", "AllocateAddress",
    "CreateRouteTable", "CreateSecurityGroup", "CreateVpcEndpoint",
  ]

  esteira = { for amb in var.ambientes : amb => {
    rede = [
      {
        sid = "LeituraDaRede"
        actions = [
          "ec2:DescribeVpcs", "ec2:DescribeVpcAttribute", "ec2:DescribeSubnets", "ec2:DescribeInternetGateways",
          "ec2:DescribeNatGateways", "ec2:DescribeAddresses", "ec2:DescribeAddressesAttribute",
          "ec2:DescribeRouteTables", "ec2:DescribeSecurityGroups", "ec2:DescribeSecurityGroupRules",
          "ec2:DescribeNetworkInterfaces", "ec2:DescribeAvailabilityZones", "ec2:DescribeAccountAttributes",
          "ec2:DescribeVpcEndpoints", "ec2:DescribePrefixLists", "ec2:DescribeManagedPrefixLists",
          "ec2:GetManagedPrefixListEntries", "ec2:DescribeNetworkAcls", "ec2:DescribeTags",
          "ec2:DescribeVpcEndpointServices", "ec2:DescribeFlowLogs",
        ]
        resources = ["*"]
      },
      {
        sid = "CriacaoDaRede" # criações e associações do EC2 não aceitam restrição por recurso nomeado
        actions = concat([for a in local.criacoes_ec2 : "ec2:${a}"], [
          "ec2:AttachInternetGateway", "ec2:CreateRoute", "ec2:ReplaceRoute", "ec2:DeleteRoute",
          "ec2:AssociateRouteTable", "ec2:DisassociateRouteTable", "ec2:ReplaceRouteTableAssociation",
          "ec2:AssociateAddress", "ec2:DisassociateAddress",
          "ec2:AuthorizeSecurityGroupIngress", "ec2:AuthorizeSecurityGroupEgress",
          "ec2:RevokeSecurityGroupIngress", "ec2:RevokeSecurityGroupEgress",
          "ec2:ModifySecurityGroupRules", "ec2:UpdateSecurityGroupRuleDescriptionsIngress",
          "ec2:UpdateSecurityGroupRuleDescriptionsEgress", "ec2:ModifyVpcEndpoint",
        ])
        resources = ["*"]
      },
      {
        sid = "RemocaoDaRedeDoAmbiente"
        actions = [
          "ec2:DeleteVpc", "ec2:DeleteSubnet", "ec2:DetachInternetGateway", "ec2:DeleteInternetGateway",
          "ec2:DeleteNatGateway", "ec2:ReleaseAddress", "ec2:DeleteRouteTable", "ec2:DeleteSecurityGroup",
          "ec2:DeleteVpcEndpoints", "ec2:ModifyVpcAttribute", "ec2:ModifySubnetAttribute",
        ]
        resources = ["*"]
        condicao  = local.tag_do_ambiente[amb]
      },
      {
        sid       = "TagsNaCriacao"
        actions   = ["ec2:CreateTags"]
        resources = ["*"]
        # Regras de SG (aws_vpc_security_group_*_rule) recebem a tag na própria Authorize*, não numa Create*.
        condicao = { test = "StringEquals", variable = "ec2:CreateAction", values = concat(local.criacoes_ec2, [
          "AuthorizeSecurityGroupIngress", "AuthorizeSecurityGroupEgress",
        ]) }
      },
      {
        sid       = "TagsDoAmbiente"
        actions   = ["ec2:CreateTags", "ec2:DeleteTags"]
        resources = ["*"]
        condicao  = local.tag_do_ambiente[amb]
      },
    ]

    computacao = [
      {
        sid = "ECSDoAmbiente"
        actions = [
          "ecs:CreateCluster", "ecs:DeleteCluster", "ecs:DescribeClusters", "ecs:UpdateCluster",
          "ecs:UpdateClusterSettings", "ecs:PutClusterCapacityProviders",
          "ecs:CreateService", "ecs:UpdateService", "ecs:DeleteService", "ecs:DescribeServices",
          "ecs:RunTask", "ecs:StopTask", "ecs:DescribeTasks",
          "ecs:DescribeServiceDeployments", "ecs:DescribeServiceRevisions", "ecs:StopServiceDeployment",
          "ecs:TagResource", "ecs:UntagResource", "ecs:ListTagsForResource",
        ]
        resources = [
          "${local.arn_regional.ecs}:cluster/quantum-${amb}-*",
          "${local.arn_regional.ecs}:service/quantum-${amb}-*/*",
          "${local.arn_regional.ecs}:task/quantum-${amb}-*/*",
          "${local.arn_regional.ecs}:task-definition/quantum-${amb}-*:*",
          "${local.arn_regional.ecs}:service-deployment/quantum-${amb}-*/*/*",
          "${local.arn_regional.ecs}:service-revision/quantum-${amb}-*/*/*",
        ]
      },
      {
        sid = "ECSSemRecurso" # task definitions e listagens: a API não aceita restrição por recurso
        actions = [
          "ecs:RegisterTaskDefinition", "ecs:DeregisterTaskDefinition", "ecs:DescribeTaskDefinition",
          "ecs:ListTaskDefinitions", "ecs:ListTasks", "ecs:ListServiceDeployments", "ecs:ListClusters",
        ]
        resources = ["*"]
      },
      {
        sid = "Imagens"
        actions = concat([
          "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability",
          "ecr:DescribeImages", "ecr:DescribeRepositories", "ecr:DescribeImageScanFindings",
          "ecr:ListImages", "ecr:ListTagsForResource",
          ], amb == "staging" ? [ # só staging publica; prod promove o mesmo digest
          "ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage",
        ] : [])
        resources = [aws_ecr_repository.app.arn]
      },
      {
        sid       = "TokenDoECR"
        actions   = ["ecr:GetAuthorizationToken"]
        resources = ["*"]
      },
    ]

    balanceador = [
      {
        sid = "BalanceadorDoAmbiente"
        actions = [
          "elasticloadbalancing:CreateLoadBalancer", "elasticloadbalancing:DeleteLoadBalancer",
          "elasticloadbalancing:ModifyLoadBalancerAttributes", "elasticloadbalancing:SetSecurityGroups",
          "elasticloadbalancing:SetSubnets", "elasticloadbalancing:SetWebAcl",
          "elasticloadbalancing:CreateTargetGroup", "elasticloadbalancing:DeleteTargetGroup",
          "elasticloadbalancing:ModifyTargetGroup", "elasticloadbalancing:ModifyTargetGroupAttributes",
          "elasticloadbalancing:CreateListener", "elasticloadbalancing:DeleteListener",
          "elasticloadbalancing:ModifyListener", "elasticloadbalancing:ModifyListenerAttributes",
          "elasticloadbalancing:CreateRule", "elasticloadbalancing:DeleteRule",
          "elasticloadbalancing:ModifyRule", "elasticloadbalancing:SetRulePriorities",
          "elasticloadbalancing:AddTags", "elasticloadbalancing:RemoveTags",
        ]
        resources = [
          "${local.arn_regional.elasticloadbalancing}:loadbalancer/app/quantum-${amb}-*/*",
          "${local.arn_regional.elasticloadbalancing}:targetgroup/quantum-${amb}-*/*",
          "${local.arn_regional.elasticloadbalancing}:listener/app/quantum-${amb}-*/*/*",
          "${local.arn_regional.elasticloadbalancing}:listener-rule/app/quantum-${amb}-*/*/*/*",
        ]
      },
      {
        sid = "LeituraDoBalanceador"
        actions = [
          "elasticloadbalancing:DescribeLoadBalancers", "elasticloadbalancing:DescribeLoadBalancerAttributes",
          "elasticloadbalancing:DescribeTargetGroups", "elasticloadbalancing:DescribeTargetGroupAttributes",
          "elasticloadbalancing:DescribeListeners", "elasticloadbalancing:DescribeListenerAttributes",
          "elasticloadbalancing:DescribeRules", "elasticloadbalancing:DescribeTags",
          "elasticloadbalancing:DescribeTargetHealth", "elasticloadbalancing:DescribeCapacityReservation",
        ]
        resources = ["*"]
      },
      {
        sid = "AutoScalingDoECS" # alvos escaláveis não têm ARN previsível
        actions = [
          "application-autoscaling:RegisterScalableTarget", "application-autoscaling:DeregisterScalableTarget",
          "application-autoscaling:DescribeScalableTargets", "application-autoscaling:PutScalingPolicy",
          "application-autoscaling:DeleteScalingPolicy", "application-autoscaling:DescribeScalingPolicies",
          "application-autoscaling:TagResource", "application-autoscaling:UntagResource",
          "application-autoscaling:ListTagsForResource",
        ]
        resources = ["*"]
      },
    ]

    observabilidade = [
      {
        sid = "LogsDoAmbiente"
        actions = [
          "logs:CreateLogGroup", "logs:DeleteLogGroup", "logs:PutRetentionPolicy", "logs:DeleteRetentionPolicy",
          "logs:TagResource", "logs:UntagResource", "logs:ListTagsForResource", "logs:TagLogGroup",
          "logs:ListTagsLogGroup", "logs:GetLogEvents", "logs:FilterLogEvents",
        ]
        resources = [
          "${local.arn_regional.logs}:log-group:/quantum/${amb}/*",
          "${local.arn_regional.logs}:log-group:/quantum/${amb}/*:*",
        ]
      },
      {
        sid       = "LeituraDosLogs"
        actions   = ["logs:DescribeLogGroups"]
        resources = ["*"]
      },
      {
        sid = "AlarmesEPaineis"
        actions = [
          "cloudwatch:PutMetricAlarm", "cloudwatch:DeleteAlarms", "cloudwatch:DescribeAlarms",
          "cloudwatch:TagResource", "cloudwatch:UntagResource", "cloudwatch:ListTagsForResource",
          "cloudwatch:PutDashboard", "cloudwatch:GetDashboard", "cloudwatch:DeleteDashboards",
        ]
        resources = [
          "${local.arn_regional.cloudwatch}:alarm:quantum-${amb}-*",
          "arn:${local.particao}:cloudwatch::${local.conta}:dashboard/quantum-${amb}-*",
        ]
      },
    ]

    banco = [
      {
        sid = "BancoDoAmbiente"
        actions = [
          "rds:CreateDBInstance", "rds:DeleteDBInstance", "rds:ModifyDBInstance", "rds:RebootDBInstance",
          "rds:CreateDBSubnetGroup", "rds:DeleteDBSubnetGroup", "rds:ModifyDBSubnetGroup",
          "rds:CreateDBParameterGroup", "rds:DeleteDBParameterGroup", "rds:ModifyDBParameterGroup",
          "rds:ResetDBParameterGroup", "rds:DescribeDBParameters",
          "rds:CreateDBSnapshot", "rds:DeleteDBSnapshot",
          "rds:AddTagsToResource", "rds:RemoveTagsFromResource", "rds:ListTagsForResource",
        ]
        resources = [
          "arn:${local.particao}:rds:${local.regiao}:${local.conta}:db:quantum-${amb}-*",
          "arn:${local.particao}:rds:${local.regiao}:${local.conta}:subgrp:quantum-${amb}-*",
          "arn:${local.particao}:rds:${local.regiao}:${local.conta}:pg:quantum-${amb}-*",
          "arn:${local.particao}:rds:${local.regiao}:${local.conta}:og:default:postgres-*",
          "arn:${local.particao}:rds:${local.regiao}:${local.conta}:snapshot:quantum-${amb}-*",
        ]
      },
      {
        sid = "LeituraDoBanco"
        actions = [
          "rds:DescribeDBInstances", "rds:DescribeDBSubnetGroups", "rds:DescribeDBParameterGroups",
          "rds:DescribeDBSnapshots", "rds:DescribeDBEngineVersions", "rds:DescribeOrderableDBInstanceOptions",
        ]
        resources = ["*"]
      },
      {
        sid       = "SenhaDoBancoGerenciadaPeloRDS" # manage_master_user_password: o RDS cria o segredo rds!db-*
        actions   = ["secretsmanager:CreateSecret", "secretsmanager:TagResource", "secretsmanager:RotateSecret"]
        resources = ["${local.arn_regional.secretsmanager}:secret:rds!db-*"]
      },
      {
        sid       = "ChaveDoSecretsManager"
        actions   = ["kms:DescribeKey"]
        resources = ["*"]
        condicao  = { test = "ForAnyValue:StringEquals", variable = "kms:ResourceAliases", values = ["alias/aws/secretsmanager"] }
      },
      {
        # ADR 016: a esteira publica o valor que vem dos secrets do GitHub (nunca lê de volta: sem GetSecretValue)
        # e marca a versão com a tag "versao" (hash) para saber se mudou.
        sid = "SegredoDaAplicacao"
        actions = [
          "secretsmanager:DescribeSecret", "secretsmanager:GetResourcePolicy",
          "secretsmanager:PutSecretValue", "secretsmanager:TagResource",
        ]
        resources = [aws_secretsmanager_secret.app[amb].arn]
      },
    ]

    armazenamento = [
      {
        sid = "ParametrosDoAmbiente"
        actions = [
          "ssm:PutParameter", "ssm:DeleteParameter", "ssm:GetParameter", "ssm:GetParameters",
          "ssm:GetParameterHistory", "ssm:LabelParameterVersion",
          "ssm:AddTagsToResource", "ssm:RemoveTagsFromResource", "ssm:ListTagsForResource",
        ]
        resources = ["${local.arn_regional.ssm}:parameter/quantum/${amb}/*"]
      },
      {
        sid       = "LeituraDosParametros"
        actions   = ["ssm:DescribeParameters"]
        resources = ["*"]
      },
      {
        sid = "BucketsDoAmbiente"
        actions = [
          "s3:CreateBucket", "s3:DeleteBucket", "s3:ListBucket", "s3:GetBucketLocation",
          "s3:GetBucketPolicy", "s3:PutBucketPolicy", "s3:DeleteBucketPolicy",
          "s3:GetBucketVersioning", "s3:PutBucketVersioning", "s3:GetEncryptionConfiguration",
          "s3:PutEncryptionConfiguration", "s3:GetBucketPublicAccessBlock", "s3:PutBucketPublicAccessBlock",
          "s3:GetBucketOwnershipControls", "s3:PutBucketOwnershipControls", "s3:GetBucketTagging",
          "s3:PutBucketTagging", "s3:GetBucketAcl", "s3:GetBucketCORS", "s3:GetBucketWebsite",
          "s3:GetBucketLogging", "s3:GetAccelerateConfiguration", "s3:GetBucketRequestPayment",
          "s3:GetReplicationConfiguration", "s3:GetLifecycleConfiguration", "s3:PutLifecycleConfiguration",
          "s3:GetBucketObjectLockConfiguration", "s3:GetObject", "s3:PutObject", "s3:DeleteObject",
          "s3:ListBucketVersions", "s3:DeleteObjectVersion",
        ]
        resources = [
          "arn:${local.particao}:s3:::quantum-${amb}-*",
          "arn:${local.particao}:s3:::quantum-${amb}-*/*",
        ]
      },
      {
        sid       = "ListarOEstado"
        actions   = ["s3:ListBucket"]
        resources = [aws_s3_bucket.estado.arn]
      },
      {
        sid       = "EstadoDoAmbiente"
        actions   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        resources = ["${aws_s3_bucket.estado.arn}/${amb}/*"]
      },
    ]

    borda = [
      {
        sid = "CloudFront" # distribuições têm ID gerado: sem ARN previsível
        actions = [
          "cloudfront:CreateDistribution", "cloudfront:GetDistribution",
          "cloudfront:GetDistributionConfig", "cloudfront:ListDistributions", "cloudfront:TagResource",
          "cloudfront:ListTagsForResource", "cloudfront:CreateInvalidation", "cloudfront:GetInvalidation",
          "cloudfront:GetCachePolicy", "cloudfront:ListCachePolicies", "cloudfront:GetOriginRequestPolicy",
          "cloudfront:ListOriginRequestPolicies", "cloudfront:GetResponseHeadersPolicy",
          "cloudfront:ListResponseHeadersPolicies",
          "cloudfront:CreateVpcOrigin", "cloudfront:GetVpcOrigin", "cloudfront:UpdateVpcOrigin",
          "cloudfront:DeleteVpcOrigin", "cloudfront:ListVpcOrigins",
        ]
        resources = ["*"]
      },
      {
        sid       = "CloudFrontDoAmbiente"
        actions   = ["cloudfront:UpdateDistribution", "cloudfront:DeleteDistribution", "cloudfront:UntagResource"]
        resources = ["*"]
        condicao  = local.tag_do_ambiente[amb]
      },
      {
        sid = "WAF"
        actions = [
          "wafv2:CreateWebACL", "wafv2:UpdateWebACL", "wafv2:GetWebACL", "wafv2:ListWebACLs",
          "wafv2:AssociateWebACL", "wafv2:DisassociateWebACL", "wafv2:GetWebACLForResource",
          "wafv2:ListResourcesForWebACL", "wafv2:TagResource", "wafv2:UntagResource",
          "wafv2:ListTagsForResource",
        ]
        resources = ["*"]
      },
      {
        sid       = "WAFDoAmbiente"
        actions   = ["wafv2:DeleteWebACL"]
        resources = ["${local.arn_regional.wafv2}:*/webacl/quantum-${amb}-*/*"]
      },
    ]

    iam = [
      {
        sid       = "CriaRolesDoAmbienteComLimite"
        actions   = ["iam:CreateRole", "iam:PutRolePolicy", "iam:PutRolePermissionsBoundary"]
        resources = ["${local.arn_iam}:role/quantum-${amb}-*"]
        condicao  = { test = "StringEquals", variable = "iam:PermissionsBoundary", values = [aws_iam_policy.limite[amb].arn] }
      },
      {
        sid = "MantemRolesDoAmbiente"
        actions = [
          "iam:GetRole", "iam:DeleteRole", "iam:GetRolePolicy", "iam:DeleteRolePolicy", "iam:ListRolePolicies",
          "iam:ListAttachedRolePolicies", "iam:ListInstanceProfilesForRole", "iam:ListRoleTags",
          "iam:TagRole", "iam:UntagRole", "iam:UpdateRole", "iam:UpdateRoleDescription",
          "iam:UpdateAssumeRolePolicy",
        ]
        resources = ["${local.arn_iam}:role/quantum-${amb}-*"]
      },
      {
        sid       = "PassaRolesDoAmbienteAoECS"
        actions   = ["iam:PassRole"]
        resources = ["${local.arn_iam}:role/quantum-${amb}-*"]
        condicao  = { test = "StringEquals", variable = "iam:PassedToService", values = ["ecs-tasks.amazonaws.com", "ecs.amazonaws.com"] }
      },
      {
        sid       = "LeituraDoLimite"
        actions   = ["iam:GetPolicy", "iam:GetPolicyVersion"]
        resources = [aws_iam_policy.limite[amb].arn]
      },
    ]
  } }

  politicas_esteira = merge([for amb, grupos in local.esteira : {
    for grupo, declaracoes in grupos : "${amb}/${grupo}" => { amb = amb, grupo = grupo, declaracoes = declaracoes }
  }]...)
}

data "aws_iam_policy_document" "esteira" {
  for_each = local.politicas_esteira

  dynamic "statement" {
    for_each = each.value.declaracoes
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

resource "aws_iam_policy" "esteira" {
  for_each = local.politicas_esteira

  name        = "quantum-github-${each.value.amb}-${each.value.grupo}"
  description = "Esteira ${each.value.amb}: ${each.value.grupo}"
  policy      = data.aws_iam_policy_document.esteira[each.key].json
}

resource "aws_iam_role_policy_attachment" "esteira" {
  for_each = local.politicas_esteira

  role       = aws_iam_role.esteira[each.value.amb].name
  policy_arn = aws_iam_policy.esteira[each.key].arn
}
