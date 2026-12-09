# PostgreSQL no RDS (ADR 004): single-AZ, sem acesso público, TLS obrigatório, senha gerada e guardada pelo próprio
# RDS no Secrets Manager (manage_master_user_password): a senha nunca passa pelo Terraform, pelo estado ou pelo
# GitHub. A aplicação migra o schema ao subir; a seed roda como task avulsa no cd.yml.
resource "aws_db_subnet_group" "principal" {
  name       = "${local.nome}-banco"
  subnet_ids = aws_subnet.privada[*].id
}

resource "aws_db_parameter_group" "principal" {
  name   = "${local.nome}-pg17"
  family = "postgres17"

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
}

resource "aws_db_instance" "principal" {
  identifier     = "${local.nome}-db"
  engine         = "postgres"
  engine_version = "17"
  instance_class = var.banco_classe

  allocated_storage     = 20
  max_allocated_storage = 0
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name                     = "quantum"
  username                    = "quantum"
  manage_master_user_password = true

  db_subnet_group_name   = aws_db_subnet_group.principal.name
  vpc_security_group_ids = [aws_security_group.banco.id]
  parameter_group_name   = aws_db_parameter_group.principal.name
  publicly_accessible    = false
  multi_az               = false # Multi-AZ documentado como evolução de prod (≈ 2x o custo)

  backup_retention_period    = var.banco_backup_dias
  copy_tags_to_snapshot      = true
  skip_final_snapshot        = !var.banco_snapshot_final
  final_snapshot_identifier  = var.banco_snapshot_final ? "${local.nome}-db-final-${formatdate("YYYYMMDDhhmm", timestamp())}" : null
  deletion_protection        = false # ambientes efêmeros (ADR 014)
  apply_immediately          = true
  auto_minor_version_upgrade = true

  lifecycle {
    ignore_changes = [final_snapshot_identifier] # o nome com data só importa no destroy
  }
}
