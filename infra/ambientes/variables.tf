variable "ambiente" {
  description = "staging | prod"
  type        = string
  validation {
    condition     = contains(["staging", "prod"], var.ambiente)
    error_message = "ambiente precisa ser staging ou prod."
  }
}

variable "regiao" {
  type    = string
  default = "us-east-1"
}

variable "imagem" {
  description = "Imagem da aplicação por digest (<repo>@sha256:...), publicada pelo cd.yml."
  type        = string
}

variable "cidr_vpc" {
  description = "Faixa da VPC do ambiente (sem sobreposição entre ambientes)."
  type        = string
}

variable "zonas" {
  description = "Zonas de disponibilidade usadas (duas: o ALB e o grupo de sub-redes do RDS exigem)."
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "cpu" {
  description = "CPU da task (unidades do Fargate)."
  type        = number
  default     = 512
}

variable "memoria" {
  description = "Memória da task (MiB)."
  type        = number
  default     = 1024
}

variable "tasks" {
  description = "Quantidade de tasks do serviço."
  type        = number
  default     = 1
}

variable "llm_modelo" {
  description = "Modelo da Anthropic (o mesmo calibrado no agent gate)."
  type        = string
}

variable "embedding_modelo" {
  description = "Modelo de embeddings da Voyage (o mesmo calibrado no agent gate)."
  type        = string
}

variable "banco_classe" {
  type    = string
  default = "db.t4g.micro"
}

variable "banco_backup_dias" {
  description = "Retenção de backup do RDS. Staging é efêmero (ADR 014): 1 dia basta."
  type        = number
  default     = 1
}

variable "banco_snapshot_final" {
  description = "Tira snapshot final no destroy (prod pode querer; staging não)."
  type        = bool
  default     = false
}

variable "retencao_logs_dias" {
  type    = number
  default = 7
}

variable "limite_requisicoes_5min" {
  description = "Rate limit do WAF por IP, em requisições por 5 minutos."
  type        = number
  default     = 300
}
