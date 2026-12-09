# Exceções de segurança aceitas

Cada exceção traz justificativa, dono e data de revisão. Uma exceção vencida reprova o CI: o job `seguranca` confere a data.
Adicionar ou renovar uma exceção é um PR com revisão.

## Dependências (pip-audit)

| ID | Pacote | Por que não se aplica | Revisar em |
|---|---|---|---|
| PYSEC-2026-311 (CVE-2026-45829) | chromadb 1.5.9 | Injeção de código pela API HTTP do servidor Chroma (`/api/v2/...`, `trust_remote_code`). Usamos só o `chromadb.EphemeralClient` dentro do processo: nenhum servidor Chroma sobe e nenhuma porta fica exposta. | 2027-01-31 |
| PYSEC-2026-3814 (CVE-2026-45833) | chromadb 1.5.9 | Mesma superfície (API HTTP autenticada do servidor). Não usada. | 2027-01-31 |
| PYSEC-2026-3815 (CVE-2026-45831) | chromadb 1.5.9 | Falha no `SimpleRBACAuthorizationProvider` do servidor. Sem servidor, sem RBAC. | 2027-01-31 |
| PYSEC-2026-3813 (CVE-2026-45830) | chromadb 1.5.9 | Autorização entre *tenants* no servidor. Um único processo e um único índice efêmero. | 2027-01-31 |

Saída definitiva: o ADR 006 avalia carregar o índice do artefato no S3 num índice em memória sem o Chroma. Se for adotado, a dependência e estas exceções saem juntas.

## Imagem (Trivy)

- O scanner de **segredos** do Trivy não roda na imagem: ele acusa como "GCP service account" docstrings do SDK da Anthropic (`anthropic/types/beta/*agent*.py`), que são falsos positivos. Os segredos são verificados no repositório pelo gitleaks (histórico inteiro). A imagem só contém `src/`, `data/` e as dependências do lock.
- Vulnerabilidades: o CI reprova HIGH/CRITICAL **com correção disponível** (`ignore-unfixed`). As sem correção aparecem no relatório e no SBOM.

## Infraestrutura (Trivy em modo IaC)

| Regra | Recurso | Por que não se aplica | Revisar em |
|---|---|---|---|
| AWS-0132 (CMK no S3) | `infra/bootstrap/estado.tf`, bucket do estado | O bucket usa SSE-S3. Uma CMK no KMS acrescentaria rotação e auditoria por chave, a US$ 1/mês por chave mais as chamadas. O acesso já é restrito pela política do bucket (só TLS, cada role na própria chave, a esteira não altera o bucket), e o estado não guarda segredo da aplicação: os segredos ficam no Secrets Manager. Marcado com `#trivy:ignore:AWS-0132` no recurso. | 2027-01-31 |

## Código (bandit)

- `src/adapters/sqlite_repositorios.py` (`listar`), B608: o `where` só junta fragmentos constantes e todo valor vai por parâmetro (`?`). Marcado com `# nosec B608` na linha.
