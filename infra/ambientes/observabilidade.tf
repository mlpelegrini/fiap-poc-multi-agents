# Book de métricas (docs/metricas.md): SLOs do serviço e painel do ambiente. Os alarmes daqui NÃO disparam rollback
# (esses estão em alarmes.tf); medem o SLO em janela de 5 minutos e aparecem no painel quando estouram.
locals {
  alb_dim = { LoadBalancer = aws_lb.app.arn_suffix }
}

resource "aws_cloudwatch_metric_alarm" "slo_disponibilidade" {
  alarm_name          = "${local.nome}-slo-disponibilidade"
  alarm_description   = "SLO de disponibilidade: respostas 5xx (aplicação + ALB) acima de ${var.slo_erro_percentual}% das requisições em 3 de 5 janelas de 5 min"
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.slo_erro_percentual
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "erro"
    expression  = "IF(req > 0, 100 * (FILL(t5xx, 0) + FILL(e5xx, 0)) / req, 0)"
    label       = "% de respostas 5xx"
    return_data = true
  }
  metric_query {
    id = "req"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "RequestCount"
      dimensions  = local.alb_dim
      stat        = "Sum"
      period      = 300
    }
  }
  metric_query {
    id = "t5xx"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "HTTPCode_Target_5XX_Count"
      dimensions  = local.alb_dim
      stat        = "Sum"
      period      = 300
    }
  }
  metric_query {
    id = "e5xx"
    metric {
      namespace   = "AWS/ApplicationELB"
      metric_name = "HTTPCode_ELB_5XX_Count"
      dimensions  = local.alb_dim
      stat        = "Sum"
      period      = 300
    }
  }
}

resource "aws_cloudwatch_metric_alarm" "slo_latencia" {
  alarm_name          = "${local.nome}-slo-latencia"
  alarm_description   = "SLO de latência: p95 do tempo de resposta da aplicação acima de ${var.slo_latencia_p95_segundos} s em 3 de 5 janelas de 5 min (a análise do agente é assíncrona e chega por SSE: não entra aqui)"
  namespace           = "AWS/ApplicationELB"
  metric_name         = "TargetResponseTime"
  dimensions          = local.alb_dim
  extended_statistic  = "p95"
  period              = 300
  evaluation_periods  = 5
  datapoints_to_alarm = 3
  threshold           = var.slo_latencia_p95_segundos
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

resource "aws_cloudwatch_dashboard" "servico" {
  dashboard_name = "${local.nome}-servico"
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "alarm", x = 0, y = 0, width = 24, height = 3
        properties = {
          title = "SLOs e rollback"
          alarms = concat([aws_cloudwatch_metric_alarm.slo_disponibilidade.arn, aws_cloudwatch_metric_alarm.slo_latencia.arn],
          [for a in aws_cloudwatch_metric_alarm.rollback : a.arn])
        }
      },
      {
        type = "metric", x = 0, y = 3, width = 12, height = 6
        properties = {
          title = "Requisições e respostas 5xx", region = var.regiao, stat = "Sum", period = 60, view = "timeSeries"
          metrics = [
            ["AWS/ApplicationELB", "RequestCount", "LoadBalancer", aws_lb.app.arn_suffix],
            [".", "HTTPCode_Target_5XX_Count", ".", "."],
            [".", "HTTPCode_ELB_5XX_Count", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 3, width = 12, height = 6
        properties = {
          title = "Tempo de resposta (s)", region = var.regiao, period = 60, view = "timeSeries"
          metrics = [
            ["AWS/ApplicationELB", "TargetResponseTime", "LoadBalancer", aws_lb.app.arn_suffix, { stat = "p50" }],
            ["...", { stat = "p95" }],
            ["...", { stat = "p99" }],
          ]
          annotations = { horizontal = [{ label = "SLO p95", value = var.slo_latencia_p95_segundos }] }
        }
      },
      {
        type = "metric", x = 0, y = 9, width = 12, height = 6
        properties = {
          title = "Tasks (CPU e memória, %)", region = var.regiao, stat = "Average", period = 60, view = "timeSeries"
          metrics = [
            ["AWS/ECS", "CPUUtilization", "ClusterName", aws_ecs_cluster.principal.name, "ServiceName", aws_ecs_service.app.name],
            [".", "MemoryUtilization", ".", ".", ".", "."],
          ]
        }
      },
      {
        type = "metric", x = 12, y = 9, width = 12, height = 6
        properties = {
          title = "Banco (CPU % e conexões)", region = var.regiao, stat = "Average", period = 60, view = "timeSeries"
          metrics = [
            ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", aws_db_instance.principal.identifier],
            [".", "DatabaseConnections", ".", "."],
          ]
        }
      },
    ]
  })
}
