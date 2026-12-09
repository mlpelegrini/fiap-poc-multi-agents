# ADR 002 — Conta, região e isolamento dos ambientes

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
O agente precisa de dois ambientes na AWS, staging e prod, com promoção controlada entre eles. O projeto é acadêmico, tem um único responsável e um teto de US$ 100 por mês (plano §8.1). A conta AWS foi criada para o projeto e o acesso humano é por IAM Identity Center (SSO), sem chave de longa duração.

## Opções
- **(a) Uma conta, dois ambientes isolados por VPC, estado do Terraform e role da esteira.** Um só Budget e um só login. O isolamento depende do IAM, e não da fronteira de conta.
- **(b) Contas separadas via AWS Organizations (staging, prod e uma de gerência).** É o padrão de mercado e dá fronteira forte de permissões e de custo. Em troca, multiplica o bootstrap (OIDC, roles e estado em cada conta) e exige SCPs e consolidação de faturamento, um trabalho que não cabe no prazo.

## Decisão
Seguimos a **(a)**, na região **`us-east-1`**.
- Cada ambiente tem uma VPC própria, sem peering entre elas, e uma chave própria no bucket do estado (`staging/`, `prod/`).
- Cada ambiente tem uma role da esteira própria (`quantum-github-staging`, `quantum-github-prod`), assumida por OIDC só por jobs do GitHub Environment de mesmo nome (ADR 013).
- A política do bucket do estado impede que a role de um ambiente leia ou grave o estado do outro.
- Os nomes dos recursos começam com `quantum-<amb>-`, e a role da esteira só cria e altera roles do IAM com esse prefixo.
- Toda permissão da esteira exige `aws:RequestedRegion = us-east-1`. Os serviços globais usados (IAM, CloudFront, WAF de CloudFront) também respondem como `us-east-1`.
- Escolhemos `us-east-1` porque é a região com todos os serviços do plano e com os menores preços, e porque é a região obrigatória do certificado do CloudFront e do WAF global.

## Consequências
- Um erro de IAM numa role de ambiente poderia afetar o outro ambiente. A mitigação está nos prefixos de nome, no limite de permissões das roles criadas e na política do bucket. Se o projeto continuar depois da disciplina, a evolução é a opção (b), e os módulos do Terraform já são parametrizados por ambiente.
- O Budget é da conta inteira e cobre os dois ambientes.
- Ficam no `infra/bootstrap` e sobrevivem ao `destroy.yml` (ADR 014): o bucket do estado, o provedor OIDC, as roles, o Budget, o ECR e o segredo da aplicação de cada ambiente. A remoção manual está no `infra/README.md`.

## Custo estimado
Bootstrap: ≈ US$ 1 por mês (US$ 0,40 por segredo, ECR e S3 por uso). O Budget não cobra pelos dois primeiros orçamentos da conta.
