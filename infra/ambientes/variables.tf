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

variable "estrategia" {
  description = "Estratégia de deploy do ECS (ADR 010): CANARY, BLUE_GREEN ou ROLLING."
  type        = string
  default     = "CANARY"
  validation {
    condition     = contains(["CANARY", "BLUE_GREEN", "ROLLING"], var.estrategia)
    error_message = "estrategia precisa ser CANARY, BLUE_GREEN ou ROLLING."
  }
}

variable "canario_percentual" {
  description = "Parcela do tráfego que vai para a versão nova durante o canário."
  type        = number
  default     = 10
}

variable "canario_minutos" {
  description = "Tempo com o canário recebendo só a parcela do tráfego."
  type        = number
  default     = 3
}

variable "espera_minutos" {
  description = "Depois de 100% na versão nova, tempo com a anterior de prontidão para rollback instantâneo."
  type        = number
  default     = 3
}

variable "alarme_5xx_por_minuto" {
  description = "Respostas 5xx (da aplicação ou do ALB) por minuto que disparam o rollback."
  type        = number
  default     = 5
}

variable "segredo_versao" {
  description = "Versão (hash) do segredo da aplicação publicada no deploy (ADR 016). Mudou -> nova task definition, e as tasks leem o valor novo."
  type        = string
  default     = "desconhecida"
}

variable "slo_erro_percentual" {
  description = "SLO de disponibilidade: % máximo de respostas 5xx em janela de 5 min (99,5% de sucesso)."
  type        = number
  default     = 0.5
}

variable "slo_latencia_p95_segundos" {
  description = "SLO de latência: p95 máximo do tempo de resposta da aplicação (páginas e API, sem a análise assíncrona)."
  type        = number
  default     = 1.5
}
