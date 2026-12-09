# Borda: CloudFront com o certificado padrão (*.cloudfront.net, sem domínio próprio) na frente do ALB interno,
# alcançado por VPC origin (o ALB não tem endereço público). WAF com regras gerenciadas e rate limit por IP.
# Nada é cacheado: as páginas e a API são dinâmicas, e o SSE precisa passar direto.
resource "aws_cloudfront_vpc_origin" "alb" {
  vpc_origin_endpoint_config {
    name                   = "${local.nome}-alb"
    arn                    = aws_lb.app.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "http-only"

    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
}

data "aws_cloudfront_cache_policy" "sem_cache" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "tudo_do_visitante" {
  name = "Managed-AllViewer" # repassa Host, cookies, query e cabeçalhos (Origin/Referer da checagem de CSRF)
}

resource "aws_wafv2_web_acl" "borda" {
  name  = "${local.nome}-waf"
  scope = "CLOUDFRONT"

  default_action {
    allow {}
  }

  rule {
    name     = "regras-comuns"
    priority = 10
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesCommonRuleSet"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${local.nome}-regras-comuns"
      sampled_requests_enabled   = true
    }
  }

  rule {
    name     = "entradas-maliciosas"
    priority = 20
    override_action {
      none {}
    }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesKnownBadInputsRuleSet"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${local.nome}-entradas-maliciosas"
      sampled_requests_enabled   = true
    }
  }

  # Cada chamada à API custa tokens de LLM: o limite por IP protege o custo, não só a disponibilidade.
  rule {
    name     = "limite-por-ip"
    priority = 30
    action {
      block {}
    }
    statement {
      rate_based_statement {
        limit              = var.limite_requisicoes_5min
        aggregate_key_type = "IP"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "${local.nome}-limite-por-ip"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${local.nome}-waf"
    sampled_requests_enabled   = true
  }
}

resource "aws_cloudfront_distribution" "principal" {
  enabled         = true
  comment         = "Quantum Commerce (${var.ambiente})"
  price_class     = "PriceClass_100"
  http_version    = "http2and3"
  is_ipv6_enabled = true
  web_acl_id      = aws_wafv2_web_acl.borda.arn

  origin {
    origin_id   = "alb"
    domain_name = aws_lb.app.dns_name

    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.alb.id
      origin_read_timeout      = 60 # máximo sem pedir aumento de cota; o agente responde bem abaixo disso
      origin_keepalive_timeout = 5
    }
  }

  default_cache_behavior {
    target_origin_id         = "alb"
    viewer_protocol_policy   = "redirect-to-https"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"]
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.sem_cache.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.tudo_do_visitante.id
    compress                 = false
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
