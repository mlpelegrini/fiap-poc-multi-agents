output "url" {
  description = "Endereço público do ambiente."
  value       = "https://${aws_cloudfront_distribution.principal.domain_name}"
}

output "cluster" {
  value = aws_ecs_cluster.principal.name
}

output "servico" {
  value = aws_ecs_service.app.name
}

output "task_definition" {
  value = aws_ecs_task_definition.app.arn
}

output "subredes_privadas" {
  description = "Sub-redes das tasks avulsas (seed)."
  value       = join(",", aws_subnet.privada[*].id)
}

output "grupo_seguranca_app" {
  value = aws_security_group.app.id
}

output "log_group" {
  value = aws_cloudwatch_log_group.app.name
}
