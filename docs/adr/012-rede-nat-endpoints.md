# ADR 012 — Rede: VPC por ambiente, um NAT Gateway, sem endpoints de interface

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
As tasks ficam em sub-redes privadas e precisam sair para a internet: APIs da Anthropic e da Voyage, ECR, Secrets Manager e CloudWatch Logs. O teto é de US$ 100/mês (plano §8.1).

## Opções
- **(a) Um NAT Gateway por ambiente,** com o endpoint gateway do S3, que é gratuito.
- **(b) NAT por zona (alta disponibilidade).** Dobra o custo do NAT.
- **(c) Endpoints de interface** (ECR API, ECR DKR, Secrets Manager, Logs). Cerca de US$ 30 a 58 por mês por ambiente, e ainda seria preciso um NAT para a Anthropic e a Voyage.
- **(d) NAT instance.** Mais barato, mas é uma máquina a manter. Descartado em 08/12/2026.

## Decisão
Seguimos a **(a)**.
- **VPC:** uma por ambiente (`10.10.0.0/16` staging, `10.20.0.0/16` prod), em 2 zonas, sem peering.
- **Sub-redes públicas:** só o NAT, com Elastic IP. Nada recebe IP público automaticamente.
- **Sub-redes privadas:** ALB interno, tasks e RDS.
- **Grupos de segurança em cadeia:** CloudFront (faixas *origin-facing*) → ALB:80 → tasks:8080 → RDS:5432. As tasks saem só pela 443 (exceção AWS-0104, justificada).
- **Internet gateway:** existe só porque o VPC origin do CloudFront o exige. Ele não roteia até o ALB.

## Consequências
- Se a zona do NAT cair, as tasks perdem a saída. Isso é aceitável para o projeto; a alta disponibilidade seria a opção (b).
- Sem *flow logs* da VPC (achado MEDIUM aceito): custo de ingestão. A observabilidade da etapa 6 usa as métricas do ALB e do WAF.

## Custo estimado
NAT ≈ US$ 0,045/h mais US$ 0,045/GB processado, e Elastic IP ≈ US$ 0,005/h. Por ambiente ligado: ≈ US$ 0,05/h.
