# Alarmes que disparam o rollback automático do deploy (ADR 010). Avaliados a cada minuto durante o canário e a
# espera; fora de um deploy, servem de alerta (etapa 6 liga notificação e painel).
locals {
  alarmes_rollback = {
    "5xx-aplicacao" = { metrica = "HTTPCode_Target_5XX_Count", descricao = "respostas 5xx da aplicação" }
    "5xx-alb"       = { metrica = "HTTPCode_ELB_5XX_Count", descricao = "respostas 5xx do próprio ALB (sem task saudável, timeout)" }
  }
}

resource "aws_cloudwatch_metric_alarm" "rollback" {
  for_each = local.alarmes_rollback

  alarm_name          = "${local.nome}-${each.key}"
  alarm_description   = "Rollback do deploy: ${each.value.descricao} acima de ${var.alarme_5xx_por_minuto}/min"
  namespace           = "AWS/ApplicationELB"
  metric_name         = each.value.metrica
  dimensions          = { LoadBalancer = aws_lb.app.arn_suffix }
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = var.alarme_5xx_por_minuto
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching" # sem tráfego não é falha
}
