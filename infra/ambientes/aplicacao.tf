# Aplicação no ECS Fargate atrás de um ALB interno (ADR 003). A imagem é a mesma do ECR para os dois ambientes,
# referenciada por digest. Segredos entram pelo ECS a partir do Secrets Manager (nunca em variável de ambiente
# em texto claro): o JSON quantum-<amb>-app (gravado à mão) e a senha do RDS (gerada pelo RDS).
data "aws_ecr_repository" "app" {
  name = "quantum/app"
}

data "aws_secretsmanager_secret" "app" {
  name = "${local.nome}-app"
}

locals {
  limite_permissoes = "arn:${local.particao}:iam::${local.conta}:policy/quantum-limite-${var.ambiente}"
  segredo_banco     = aws_db_instance.principal.master_user_secret[0].secret_arn
  chaves_do_app = [
    "ANTHROPIC_API_KEY", "VOYAGE_API_KEY", "OPERADOR_USUARIO", "OPERADOR_SENHA", "SESSAO_SEGREDO", "API_ATENDER_TOKEN",
  ]
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/quantum/${var.ambiente}/app"
  retention_in_days = var.retencao_logs_dias
}

# Role de execução: o ECS usa para puxar a imagem, gravar logs e ler os segredos. A aplicação em si não recebe
# role (task role): ela não chama nenhuma API da AWS.
data "aws_iam_policy_document" "confianca_ecs" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.conta]
    }
  }
}

resource "aws_iam_role" "execucao" {
  name                 = "${local.nome}-execucao"
  assume_role_policy   = data.aws_iam_policy_document.confianca_ecs.json
  permissions_boundary = local.limite_permissoes
}

data "aws_iam_policy_document" "execucao" {
  statement {
    sid       = "PuxarImagem"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = [data.aws_ecr_repository.app.arn]
  }
  statement {
    sid       = "TokenDoECR" # a API não aceita restrição por recurso
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    sid       = "Logs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }
  statement {
    sid       = "Segredos"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [data.aws_secretsmanager_secret.app.arn, local.segredo_banco]
  }
}

resource "aws_iam_role_policy" "execucao" {
  name   = "${local.nome}-execucao"
  role   = aws_iam_role.execucao.id
  policy = data.aws_iam_policy_document.execucao.json
}

resource "aws_ecs_cluster" "principal" {
  name = "${local.nome}-cluster"
}

resource "aws_ecs_task_definition" "app" {
  family                   = "${local.nome}-app"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memoria
  execution_role_arn       = aws_iam_role.execucao.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  # Sistema de arquivos somente leitura: só /tmp e /dados são graváveis (volumes efêmeros da task).
  volume { name = "tmp" }
  volume { name = "dados" }

  container_definitions = jsonencode([{
    name                   = "app"
    image                  = var.imagem
    essential              = true
    readonlyRootFilesystem = true
    stopTimeout            = 30
    portMappings           = [{ containerPort = 8080, protocol = "tcp" }]
    linuxParameters        = { initProcessEnabled = true }
    mountPoints = [
      { sourceVolume = "tmp", containerPath = "/tmp", readOnly = false },
      { sourceVolume = "dados", containerPath = "/dados", readOnly = false },
    ]
    environment = [
      { name = "AMBIENTE", value = var.ambiente },
      { name = "LLM_PROVIDER", value = "anthropic" },
      { name = "ANTHROPIC_LLM_MODEL", value = var.llm_modelo },
      { name = "VOYAGE_EMBEDDING_MODEL", value = var.embedding_modelo },
      { name = "DATABASE_URL", value = "postgresql://quantum@${aws_db_instance.principal.address}:5432/quantum?sslmode=require" },
      { name = "HOST", value = "0.0.0.0" },
      { name = "PORT", value = "8080" },
      { name = "FORWARDED_ALLOW_IPS", value = var.cidr_vpc },
      { name = "COOKIE_SEGURO", value = "1" },
      # O CloudFront repassa o Host do visitante (política AllViewer): a aplicação só aceita o domínio da distribuição.
      { name = "HOSTS_PERMITIDOS", value = aws_cloudfront_distribution.principal.domain_name },
    ]
    secrets = concat(
      [for k in local.chaves_do_app : { name = k, valueFrom = "${data.aws_secretsmanager_secret.app.arn}:${k}::" }],
      [{ name = "PGPASSWORD", valueFrom = "${local.segredo_banco}:password::" }],
    )
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group         = aws_cloudwatch_log_group.app.name
        awslogs-region        = var.regiao
        awslogs-stream-prefix = "app"
      }
    }
  }])
}

resource "aws_lb" "app" {
  name                       = "${local.nome}-alb"
  internal                   = true
  load_balancer_type         = "application"
  subnets                    = aws_subnet.privada[*].id
  security_groups            = [aws_security_group.alb.id]
  drop_invalid_header_fields = true
  idle_timeout               = 120 # SSE manda batimento a cada 15 s; respostas do agente podem levar dezenas de segundos
}

resource "aws_lb_target_group" "app" {
  name                 = "${local.nome}-app"
  port                 = 8080
  protocol             = "HTTP"
  target_type          = "ip"
  vpc_id               = aws_vpc.principal.id
  deregistration_delay = 30

  health_check {
    path                = "/health/ready" # pronto = banco acessível; antes disso, sem tráfego
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }
}

# Exceção AWS-0054 (listener HTTP) registrada em docs/seguranca/excecoes.md: o ALB é interno e o único cliente é o
# CloudFront, pela rede da AWS (VPC origin); o visitante usa HTTPS até o CloudFront.
#trivy:ignore:AWS-0054
resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_ecs_service" "app" {
  name            = "${local.nome}-app"
  cluster         = aws_ecs_cluster.principal.id
  task_definition = aws_ecs_task_definition.app.arn
  desired_count   = var.tasks
  launch_type     = "FARGATE"

  # A indexação da base (embeddings) roda ao subir: a task tem até 5 min antes de contar o health check.
  health_check_grace_period_seconds  = 300
  deployment_minimum_healthy_percent = 100
  deployment_maximum_percent         = 200

  deployment_circuit_breaker {
    enable   = true
    rollback = true # deploy que não fica saudável volta sozinho para a versão anterior
  }

  network_configuration {
    subnets          = aws_subnet.privada[*].id
    security_groups  = [aws_security_group.app.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = aws_lb_target_group.app.arn
    container_name   = "app"
    container_port   = 8080
  }

  depends_on = [aws_lb_listener.http]
}
