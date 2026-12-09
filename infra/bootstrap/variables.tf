variable "regiao" {
  description = "Região única do projeto (ADR 002)."
  type        = string
  default     = "us-east-1"
}

variable "github_repositorio" {
  description = "owner/repo autorizado a assumir as roles."
  type        = string
  default     = "mlpelegrini/fiap-poc-multi-agents"
}

variable "github_sub_prefixo" {
  description = <<-EOT
    Prefixo do claim sub do token OIDC. O repositório usa o sub imutável do GitHub (com os IDs do dono e do
    repositório), conferido em GET /repos/{repo}/actions/oidc/customization/sub. Trocar o nome do repositório
    não muda este valor; recriá-lo, sim.
  EOT
  type        = string
  default     = "repo:mlpelegrini@67420291/fiap-poc-multi-agents@1490526613"
}

variable "ambientes" {
  description = "GitHub Environments que recebem uma role cada (o sub do token traz environment:<nome>)."
  type        = set(string)
  default     = ["staging", "prod"]
}

variable "orcamento_usd" {
  description = "Teto mensal da conta (decisão de 08/12/2026, plano §8.1)."
  type        = number
  default     = 100
}

variable "alerta_email" {
  description = "E-mail dos alertas do Budget. Passe por TF_VAR_alerta_email; nunca grave no repositório."
  type        = string
  sensitive   = true

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alerta_email))
    error_message = "alerta_email precisa ser um e-mail."
  }
}
