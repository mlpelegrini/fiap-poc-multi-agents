# Recursos que sobrevivem ao destroy diário dos ambientes (decisão de 09/12/2026: ambientes efêmeros).

# Repositório único de imagens: a mesma imagem (mesmo digest) é testada em staging e promovida para prod.
# A esteira de staging publica; a de prod só lê.
resource "aws_ecr_repository" "app" {
  name                 = "quantum/app"
  image_tag_mutability = "IMMUTABLE" # tag = SHA do commit; nunca reescrita
  force_delete         = false

  image_scanning_configuration {
    scan_on_push = true # scan básico, sem custo (o Trivy do CI continua sendo o gate)
  }

  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "Mantém as 30 imagens mais recentes"
      selection = {
        tagStatus   = "any"
        countType   = "imageCountMoreThan"
        countNumber = 30
      }
      action = { type = "expire" }
    }]
  })
}

# Um segredo por ambiente, em JSON, com as chaves da aplicação. O Terraform cria só o recipiente: o valor é
# gravado por você (aws secretsmanager put-secret-value, ver infra/README.md) e nunca passa pelo repositório,
# pelo GitHub ou pelo estado. Fica no bootstrap para não precisar ser regravado a cada recriação do ambiente.
resource "aws_secretsmanager_secret" "app" {
  for_each = var.ambientes

  name                    = "quantum-${each.value}-app"
  description             = "Chaves da aplicação (${each.value}): ANTHROPIC_API_KEY, VOYAGE_API_KEY, OPERADOR_USUARIO, OPERADOR_SENHA, SESSAO_SEGREDO, API_ATENDER_TOKEN"
  recovery_window_in_days = 7
}

# Service-linked roles que o ECS, o ELB, o RDS, o Auto Scaling e o CloudFront (VPC origin) criariam sozinhos no primeiro uso. Criadas aqui,
# por um administrador, para que a esteira não precise de iam:CreateServiceLinkedRole.
resource "aws_iam_service_linked_role" "servico" {
  for_each = toset([
    "ecs.amazonaws.com",
    "elasticloadbalancing.amazonaws.com",
    "rds.amazonaws.com",
    "ecs.application-autoscaling.amazonaws.com",
    "vpcorigin.cloudfront.amazonaws.com", # CloudFront alcança o ALB privado (VPC origin, ADR 003)
  ])
  aws_service_name = each.value
}
