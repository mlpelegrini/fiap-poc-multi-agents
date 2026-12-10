# ADR 014 — Ambientes efêmeros com desligamento diário

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
O projeto é um experimento acadêmico com teto de US$ 100 por mês (plano §8.1). Cada ambiente ligado custa cerca de US$ 3,30 por dia, a maior parte em NAT Gateway, ALB e RDS, que cobram por hora mesmo sem uso. O responsável não quer os ambientes ligados o tempo todo.

## Opções
- **(a) Ambientes ligados o tempo todo, destruídos só ao fim (`DESTRUIR_EM_<AMB>`).** É simples, mas custa cerca de US$ 100 por mês por ambiente.
- **(b) Escalar para zero fora de uso (ECS com 0 tasks, RDS parado).** Não resolve: NAT Gateway e ALB continuam cobrando, e o RDS religa sozinho depois de 7 dias.
- **(c) Ambientes efêmeros: criados sob demanda e destruídos por agendamento diário.** O Terraform recria tudo em cerca de 15 minutos.

## Decisão
Seguimos a **(c)**.
- **Ligar:** `infra.yml` sob demanda (`workflow_dispatch`) e no merge, quando for o caso. Ele cria a infraestrutura, faz o deploy, roda as migrações e a seed.
- **Desligar:** o `destroy.yml` roda todo dia às **23h de Brasília** (02:00 UTC) e destrói os ambientes ligados. Também pode ser disparado à mão, com a confirmação do nome do ambiente; prod exige aprovação.
- **Manter ligado:** a variable `MANTER_LIGADO_ATE` (`AAAA-MM-DD`, uma por ambiente) suspende o desligamento até a data, para a correção ou uma demonstração.
- **O que sobrevive** fica no `infra/bootstrap`, por custar centavos e por não poder ser recriado a cada dia sem trabalho manual:
  - o estado do Terraform;
  - o provedor OIDC e as roles;
  - o Budget;
  - o ECR, porque a imagem testada em staging é a mesma promovida para prod;
  - o segredo da aplicação, porque o valor é gravado por um humano.

## Consequências
- Os dados do RDS se perdem a cada destroy. A seed recria a base fictícia, e os atendimentos feitos na sessão somem. Em prod, o `destroy.yml` aceita *snapshot* final opcional.
- O primeiro acesso do dia espera a criação: cerca de 15 minutos, a maior parte no RDS.
- A URL do CloudFront muda a cada recriação. Com um domínio próprio, ela seria estável; não temos domínio, e o `infra.yml` publica a URL nova no resumo do job.

## Custo estimado
≈ US$ 0,14 por hora por ambiente ligado (≈ US$ 3,30 por dia). Uma tarde de 4 horas custa ≈ US$ 0,55. Bootstrap: ≈ US$ 1 por mês (segredos, ECR e S3).

## Nota de implementação (09/12/2026, etapa 3b)
"Ligar" é o `cd.yml` disparado à mão a partir da `main`: reaproveita a imagem do SHA se já existir e aplica o ambiente. O desligamento automático vale para o staging, e a variable é `MANTER_LIGADO_ATE_STAGING`. Prod entra na etapa 4: um destroy agendado de prod esperaria a aprovação do Environment todas as noites, e a forma de tratar isso será decidida lá.

## Nota de implementação (10/12/2026, etapa 4)
Prod é desligado à mão pelo `destroy.yml`, com a aprovação do Environment `prod` e o snapshot final do RDS (`prod.tfvars`). O desligamento agendado de prod continua em aberto, porque a role de prod só é emitida depois de uma aprovação. Para a correção, prod fica ligado do início ao fim do período de avaliação.
