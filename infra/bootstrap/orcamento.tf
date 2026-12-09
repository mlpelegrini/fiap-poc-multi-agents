# Budget mensal da conta (plano §8.1): alertas em 50%, 80% e 100% do real e 100% do previsto.
# O e-mail entra por TF_VAR_alerta_email e fica só no estado (bucket privado e criptografado).
resource "aws_budgets_budget" "mensal" {
  name         = "quantum-mensal"
  budget_type  = "COST"
  limit_amount = tostring(var.orcamento_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = [50, 80, 100]
    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.alerta_email]
    }
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alerta_email]
  }
}
