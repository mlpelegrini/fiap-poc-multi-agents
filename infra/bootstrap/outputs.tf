output "bucket_estado" {
  description = "Bucket do estado: vai na variable TF_STATE_BUCKET do repositório."
  value       = aws_s3_bucket.estado.bucket
}

output "roles_esteira" {
  description = "ARN da role de cada ambiente: vai na variable AWS_ROLE_ARN do GitHub Environment correspondente."
  value       = { for amb, r in aws_iam_role.esteira : amb => r.arn }
}

output "repositorio_imagens" {
  description = "URL do ECR: vai na variable ECR_REPOSITORIO do repositório."
  value       = aws_ecr_repository.app.repository_url
}

output "segredos_app" {
  description = "Nome do segredo de cada ambiente (o valor é gravado à mão; ver infra/README.md)."
  value       = { for amb, s in aws_secretsmanager_secret.app : amb => s.name }
}

output "limites" {
  description = "Limite de permissões obrigatório das roles criadas pela esteira em cada ambiente."
  value       = { for amb, p in aws_iam_policy.limite : amb => p.arn }
}

output "regiao" {
  value = var.regiao
}
