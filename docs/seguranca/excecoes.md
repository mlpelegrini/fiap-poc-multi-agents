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
| PYSEC-2026-4403 (CVE-2026-111182) | orjson 3.13.0 | Colisão de hash em `orjson.loads()`. O `orjson` entra só como dependência do chromadb, que o usa apenas no cliente e no servidor HTTP (`chromadb/api/fastapi.py`, `base_http_client.py`, `server/fastapi`). Usamos o `EphemeralClient`, dentro do processo: esse código não roda. A aplicação não importa o `orjson` nem usa `ORJSONResponse` do FastAPI. Publicada em 10/12/2026, sem versão corrigida: atualizar o lock assim que sair. | 2027-01-31 |
| PYSEC-2026-4404 (CVE-2026-111186) | orjson 3.13.0 | *Heap overflow* em `orjson.dumps()`. Mesma superfície: só o HTTP do chromadb, não usado. Sem correção publicada. | 2027-01-31 |
| PYSEC-2026-4405 (CVE-2026-111189) | orjson 3.13.0 | *Use-after-free* em `orjson.loads()` com `memoryview`. Mesma superfície. Sem correção publicada. | 2027-01-31 |
| PYSEC-2026-4406 (CVE-2026-120506) | orjson 3.13.0 | *Heap overflow* em `orjson.dumps()` com listas aninhadas. Mesma superfície. Sem correção publicada. | 2027-01-31 |

Saída definitiva: o ADR 006 avalia carregar o índice do artefato no S3 num índice em memória sem o Chroma. Se for adotado, a dependência e estas exceções (inclusive as do `orjson`, que só entra pelo chromadb) saem juntas.

## Imagem (Trivy)

- O scanner de **segredos** do Trivy não roda na imagem: ele acusa como "GCP service account" docstrings do SDK da Anthropic (`anthropic/types/beta/*agent*.py`), que são falsos positivos. Os segredos são verificados no repositório pelo gitleaks (histórico inteiro). A imagem só contém `src/`, `data/` e as dependências do lock.
- Vulnerabilidades: o CI reprova HIGH/CRITICAL **com correção disponível** (`ignore-unfixed`). As sem correção aparecem no relatório e no SBOM.

## Infraestrutura (Trivy em modo IaC)

| Regra | Recurso | Por que não se aplica | Revisar em |
|---|---|---|---|
| AWS-0132 (CMK no S3) | `infra/bootstrap/estado.tf`, bucket do estado | O bucket usa SSE-S3. Uma CMK no KMS acrescentaria rotação e auditoria por chave, a US$ 1/mês por chave mais as chamadas. O acesso já é restrito pela política do bucket (só TLS, cada role na própria chave, a esteira não altera o bucket), e o estado não guarda segredo da aplicação: os segredos ficam no Secrets Manager. Marcado com `#trivy:ignore:AWS-0132` no recurso. | 2027-01-31 |
| AWS-0054 (listener HTTP no ALB) | `infra/ambientes/aplicacao.tf` | O ALB é **interno** (sem endereço público) e só é alcançado pelo CloudFront por VPC origin, dentro da rede da AWS. O visitante usa HTTPS até o CloudFront. HTTPS no ALB exigiria um certificado de domínio próprio, que o projeto não tem. Marcado com `#trivy:ignore:AWS-0054`. | 2027-01-31 |
| AWS-0104 (saída irrestrita) | `infra/ambientes/seguranca.tf`, SG das tasks | A saída é **só a porta 443**, pelo NAT. As APIs da Anthropic e da Voyage não publicam faixas de IP fixas. O banco tem regra própria para o SG do RDS. Marcado com `#trivy:ignore:AWS-0104`. | 2027-01-31 |

Achados MEDIUM aceitos (o CI só reprova HIGH/CRITICAL), registrados para a revisão:
- **AWS-0010** (CloudFront sem log de acesso) e **AWS-0178** (VPC sem flow logs): custo de armazenamento e de ingestão. A observabilidade da etapa 6 usa as métricas do WAF e do ALB.
- **AWS-0077** (backup curto) e **AWS-0177** (sem proteção contra remoção) no RDS: o staging é efêmero e recriado todo dia pela seed (ADR 014). Prod usa 7 dias de backup e snapshot final.
- **AWS-0176** (autenticação IAM no RDS): a senha é gerada e rotacionável pelo próprio RDS, e a aplicação a recebe do Secrets Manager.

## Código (bandit)

- `src/adapters/sqlite_repositorios.py` (`listar`), B608: o `where` só junta fragmentos constantes e todo valor vai por parâmetro (`?`). Marcado com `# nosec B608` na linha.
