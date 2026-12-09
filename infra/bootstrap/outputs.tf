output "bucket_estado" {
  description = "Bucket do estado: vai na variable TF_STATE_BUCKET do repositório."
  value       = aws_s3_bucket.estado.bucket
}

output "roles_esteira" {
  description = "ARN da role de cada ambiente: vai na variable AWS_ROLE_ARN do GitHub Environment correspondente."
  value       = { for amb, r in aws_iam_role.esteira : amb => r.arn }
}

output "regiao" {
  value = var.regiao
}
