# GitOps (ADR 008): a configuração do multiagente vem de gitops/<ambiente>/agents.yaml, versionado no Git.
# - Vai para a task definition (variáveis de ambiente): mudar o arquivo cria uma revisão nova e o ECS troca as tasks
#   com o mesmo canário e rollback por alarme de uma imagem nova.
# - Fica gravada no SSM (/quantum/<amb>/agents) como registro auditável da configuração ativa no ambiente.
# - O hash dos prompts é recalculado aqui do mesmo jeito que infra/gitops.py; se o código não estiver na versão que o
#   arquivo declara, o apply é recusado (precondition na task definition).
locals {
  raiz_repositorio = "${path.module}/../.."
  gitops_arquivo   = "${local.raiz_repositorio}/gitops/${var.ambiente}/agents.yaml"
  gitops           = yamldecode(file(local.gitops_arquivo))
  gitops_versao    = substr(sha256(replace(file(local.gitops_arquivo), "\r\n", "\n")), 0, 16)
  prompts_versao_codigo = substr(sha256(join("", [
    for f in local.gitops.prompts.arquivos : sha256(replace(file("${local.raiz_repositorio}/${f}"), "\r\n", "\n"))
  ])), 0, 16)

  gitops_env = concat(
    [
      { name = "LLM_PROVIDER", value = local.gitops.modelo.provedor },
      { name = "ANTHROPIC_LLM_MODEL", value = local.gitops.modelo.llm },
      { name = "VOYAGE_EMBEDDING_MODEL", value = local.gitops.modelo.embedding },
      { name = "LLM_MAX_TOKENS", value = tostring(local.gitops.decodificacao.max_tokens) },
      { name = "RETRIEVAL_K", value = tostring(local.gitops.recuperacao.k) },
      { name = "RECUPERACAO_MINIMA", value = tostring(local.gitops.recuperacao.similaridade_minima) },
      { name = "PROMPTS_VERSAO", value = local.gitops.prompts.versao },
      { name = "GITOPS_VERSAO", value = local.gitops_versao },
    ],
    local.gitops.decodificacao.temperature == null ? [] : [
      { name = "LLM_TEMPERATURE", value = tostring(local.gitops.decodificacao.temperature) },
    ],
  )
}

resource "aws_ssm_parameter" "agents" {
  name        = "/quantum/${var.ambiente}/agents"
  description = "Configuração ativa do multiagente (gitops/${var.ambiente}/agents.yaml, versão ${local.gitops_versao})"
  type        = "String"
  tier        = "Standard"
  value       = jsonencode(merge(local.gitops, { gitops_versao = local.gitops_versao }))
}
