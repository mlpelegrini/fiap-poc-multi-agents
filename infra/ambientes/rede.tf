# Rede do ambiente (ADR 012): VPC própria, 2 zonas, sub-redes públicas só para o NAT, privadas para o ALB
# (interno, alcançado pelo CloudFront por VPC origin), as tasks e o RDS. Um NAT Gateway (decisão de 08/12/2026)
# e o endpoint gateway do S3 (grátis); sem endpoints de interface.
resource "aws_vpc" "principal" {
  cidr_block           = var.cidr_vpc
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${local.nome}-vpc" }
}

# O VPC origin do CloudFront exige um internet gateway na VPC (não é usado para rotear até o ALB).
resource "aws_internet_gateway" "principal" {
  vpc_id = aws_vpc.principal.id
  tags   = { Name = "${local.nome}-igw" }
}

resource "aws_subnet" "publica" {
  count                   = length(var.zonas)
  vpc_id                  = aws_vpc.principal.id
  availability_zone       = var.zonas[count.index]
  cidr_block              = cidrsubnet(var.cidr_vpc, 8, count.index)
  map_public_ip_on_launch = false # nada recebe IP público automático; o NAT usa um Elastic IP
  tags                    = { Name = "${local.nome}-publica-${var.zonas[count.index]}" }
}

resource "aws_subnet" "privada" {
  count             = length(var.zonas)
  vpc_id            = aws_vpc.principal.id
  availability_zone = var.zonas[count.index]
  cidr_block        = cidrsubnet(var.cidr_vpc, 8, 10 + count.index)
  tags              = { Name = "${local.nome}-privada-${var.zonas[count.index]}" }
}

resource "aws_eip" "nat" {
  domain = "vpc"
  tags   = { Name = "${local.nome}-nat" }
}

# Um NAT só (custo, plano §8.1): se a zona dele cair, as tasks perdem a saída para a Anthropic e a Voyage.
resource "aws_nat_gateway" "principal" {
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.publica[0].id
  tags          = { Name = "${local.nome}-nat" }

  depends_on = [aws_internet_gateway.principal]
}

resource "aws_route_table" "publica" {
  vpc_id = aws_vpc.principal.id
  tags   = { Name = "${local.nome}-publica" }
}

resource "aws_route" "publica_internet" {
  route_table_id         = aws_route_table.publica.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.principal.id
}

resource "aws_route_table_association" "publica" {
  count          = length(var.zonas)
  subnet_id      = aws_subnet.publica[count.index].id
  route_table_id = aws_route_table.publica.id
}

resource "aws_route_table" "privada" {
  vpc_id = aws_vpc.principal.id
  tags   = { Name = "${local.nome}-privada" }
}

resource "aws_route" "privada_nat" {
  route_table_id         = aws_route_table.privada.id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.principal.id
}

resource "aws_route_table_association" "privada" {
  count          = length(var.zonas)
  subnet_id      = aws_subnet.privada[count.index].id
  route_table_id = aws_route_table.privada.id
}

# S3 sem passar pelo NAT (camadas da imagem do ECR vêm do S3): endpoint gateway, sem custo.
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.principal.id
  service_name      = "com.amazonaws.${var.regiao}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.privada.id]
  tags              = { Name = "${local.nome}-s3" }
}
