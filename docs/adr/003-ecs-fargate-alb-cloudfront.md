# ADR 003 — ECS Fargate atrás de ALB interno, publicado pelo CloudFront (VPC origin) com WAF

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
A aplicação é um serviço web FastAPI com SSE (o painel do operador acompanha os atendimentos ao vivo), uma API autenticada por token (`POST /api/atender`) e chamadas ao LLM que levam dezenas de segundos. Ela precisa de PostgreSQL, de segredos e de HTTPS público. O projeto não tem domínio próprio, e a fase pede blue/green ou canário com rollback na etapa 4.

## Opções
- **(a) ECS Fargate + ALB público com HTTPS.** Exige um certificado do ACM para um domínio próprio, que o projeto não tem.
- **(b) ECS Fargate + ALB público em HTTP, atrás do CloudFront.** O tráfego entre o CloudFront e o ALB passaria pela internet sem criptografia, e o ALB ficaria exposto: o grupo de segurança pode restringir às faixas do CloudFront, mas qualquer distribuição de qualquer conta usa as mesmas faixas.
- **(c) ECS Fargate + ALB interno, alcançado pelo CloudFront por *VPC origin*.** O ALB não tem endereço público. O CloudFront entra na VPC por uma interface de rede gerenciada, pela rede da AWS. O visitante usa HTTPS com o certificado padrão `*.cloudfront.net`.
- **(d) ECS Express Mode / App Runner.** Menos código, mas menos controle de ALB, WAF e blue/green. O App Runner está fechado a novos clientes.

## Decisão
Seguimos a **(c)**.
- **ECS Fargate:** 0,5 vCPU e 1 GB, 1 task, em sub-redes privadas, com sistema de arquivos somente leitura, só `/tmp` e `/dados` graváveis.
  - **Deploy:** rolling, com *circuit breaker* e rollback automático. O blue/green nativo do ECS entra na etapa 4.
  - **Segredos:** entram pelo ECS a partir do Secrets Manager. São o JSON `quantum-<amb>-app` e a senha do RDS, gerada pelo próprio RDS.
  - **Role:** a task não recebe role (task role), porque a aplicação não chama APIs da AWS. A role de execução só puxa a imagem, grava logs e lê os dois segredos, com as actions por extenso e o limite de permissões do ambiente (ADR 013).
- **ALB interno:** `drop_invalid_header_fields` ligado, *idle timeout* de 120 s e health check em `/health/ready`, que só fica pronto com o banco acessível.
- **CloudFront:**
  - sem cache (política `CachingDisabled`), para que as páginas, a API e o SSE passem direto;
  - repassa o Host do visitante (`AllViewer`); a aplicação só aceita o domínio da distribuição (`HOSTS_PERMITIDOS`), e a checagem de Origin contra CSRF continua valendo;
  - *timeout* de leitura da origem de 60 s, o máximo sem pedir cota. O SSE manda batimento a cada 15 s.
- **WAF na distribuição:**
  - regras gerenciadas `CommonRuleSet` e `KnownBadInputs`;
  - *rate limit* de 300 requisições por 5 minutos por IP, porque cada chamada à API custa tokens de LLM.

## Consequências
- Exceção AWS-0054 (listener HTTP no ALB), justificada: o ALB é interno e só o CloudFront o alcança (`docs/seguranca/excecoes.md`).
- **URL efêmera:** muda a cada recriação do ambiente (ADR 014). O `cd.yml` publica a URL no resumo e no Environment do GitHub.
- **Tempo de criação:** o VPC origin pode levar até 15 minutos. Ligar um ambiente leva de 15 a 25 minutos.
- **Respostas longas:** uma resposta do agente acima de 60 s seria cortada pelo CloudFront. A medição do gate mostra respostas bem abaixo disso. Se mudar, o caminho é pedir o aumento da cota (até 180 s).

## Custo estimado (us-east-1, por ambiente ligado)
Fargate ≈ US$ 0,025/h, ALB ≈ US$ 0,03/h, WAF ≈ US$ 0,011/h (US$ 8/mês rateado), CloudFront na camada gratuita. Com rede e RDS (ADR 012 e 004): ≈ **US$ 0,14/h**, ou US$ 3,30 por dia ligado.
