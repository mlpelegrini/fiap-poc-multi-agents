# Grupos de segurança: cada camada só fala com a seguinte.
#   CloudFront (faixas origin-facing) -> ALB :80 -> tasks :8080 -> RDS :5432
#   tasks -> internet :443 pelo NAT (APIs da Anthropic e da Voyage, ECR, Secrets Manager, Logs)
data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_security_group" "alb" {
  name        = "${local.nome}-alb"
  description = "ALB interno: so recebe do CloudFront (VPC origin)"
  vpc_id      = aws_vpc.principal.id
  tags        = { Name = "${local.nome}-alb" }
}

resource "aws_vpc_security_group_ingress_rule" "alb_cloudfront" {
  security_group_id = aws_security_group.alb.id
  description       = "HTTP vindo do CloudFront (faixas origin-facing)"
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
}

resource "aws_vpc_security_group_egress_rule" "alb_tasks" {
  security_group_id            = aws_security_group.alb.id
  description                  = "Encaminha para as tasks"
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
  referenced_security_group_id = aws_security_group.app.id
}

resource "aws_security_group" "app" {
  name        = "${local.nome}-app"
  description = "Tasks do ECS: recebem so do ALB"
  vpc_id      = aws_vpc.principal.id
  tags        = { Name = "${local.nome}-app" }
}

resource "aws_vpc_security_group_ingress_rule" "app_alb" {
  security_group_id            = aws_security_group.app.id
  description                  = "HTTP do ALB"
  ip_protocol                  = "tcp"
  from_port                    = 8080
  to_port                      = 8080
  referenced_security_group_id = aws_security_group.alb.id
}

# Exceção AWS-0104 registrada em docs/seguranca/excecoes.md: as APIs da Anthropic e da Voyage não têm faixa de IP
# fixa; a saída é só HTTPS e passa pelo NAT.
#trivy:ignore:AWS-0104
resource "aws_vpc_security_group_egress_rule" "app_https" {
  security_group_id = aws_security_group.app.id
  description       = "HTTPS para APIs externas e da AWS (via NAT)"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "app_banco" {
  security_group_id            = aws_security_group.app.id
  description                  = "PostgreSQL"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.banco.id
}

resource "aws_security_group" "banco" {
  name        = "${local.nome}-banco"
  description = "RDS: recebe so das tasks"
  vpc_id      = aws_vpc.principal.id
  tags        = { Name = "${local.nome}-banco" }
}

resource "aws_vpc_security_group_ingress_rule" "banco_app" {
  security_group_id            = aws_security_group.banco.id
  description                  = "PostgreSQL das tasks"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.app.id
}
