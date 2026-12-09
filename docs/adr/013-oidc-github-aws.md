# ADR 013 — Acesso da esteira à AWS por OIDC, uma role por GitHub Environment, actions por extenso

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
A esteira precisa aplicar o Terraform e publicar imagens e tasks na AWS. As instruções da fase proíbem segredo em texto claro no repositório, em imagem, em variável de workflow ou em log. O repositório já usa o *sub* imutável do GitHub (`repo:mlpelegrini@67420291/fiap-poc-multi-agents@1490526613:...`), o mesmo da federação com a Anthropic.
Regra do responsável pelo projeto (09/12/2026): **nenhuma permissão com curinga; toda action escrita por extenso.**

## Opções
- **(a) Access key de um usuário IAM guardada em *secret* do GitHub.** É uma credencial de longa duração, que precisa de rotação e vaza se o *secret* vazar.
- **(b) OIDC do GitHub, uma role por ambiente, com a confiança presa ao `environment:<amb>` do *sub*.** A credencial é temporária (1 h) e emitida por job. Prod herda a aprovação manual do GitHub Environment, que acontece antes de o token existir.
- **(c) OIDC com uma role só e a confiança em `ref:refs/heads/main`.** Staging e prod passariam a ter o mesmo poder.

Para as permissões, as alternativas eram as políticas gerenciadas pela AWS (`PowerUserAccess`, `AdministratorAccess`), mais curtas mas cheias de curingas, ou uma lista explícita por serviço.

## Decisão
Seguimos a **(b)**, com a lista explícita.
- **Confiança:** exige `aud = sts.amazonaws.com`, o *sub* exato `…:environment:<amb>` e `repository = mlpelegrini/fiap-poc-multi-agents`.
- **Permissões:** oito políticas gerenciadas por ambiente (`quantum-github-<amb>-{rede, computacao, balanceador, observabilidade, banco, armazenamento, borda, iam}`). A divisão é para caber no limite de 6.144 caracteres por política. Regras:
  - toda action por extenso; nenhuma tem `*`, nem como prefixo (`ec2:Describe*`);
  - `Resource: "*"` só onde a API não aceita restrição por recurso: criações do EC2, `Describe`/`List`, `ecr:GetAuthorizationToken`, distribuições do CloudFront, alvos do Auto Scaling. Nos demais casos, o ARN tem o prefixo do ambiente (`quantum-<amb>-`, `/quantum/<amb>/`);
  - toda permissão exige `aws:RequestedRegion = us-east-1`;
  - remoções no EC2 e alterações/remoções no CloudFront exigem a tag `ambiente = <amb>` no recurso;
  - o estado do Terraform só pode ser lido e gravado na chave do próprio ambiente;
  - o ECR é publicado só por staging; prod só lê e promove o mesmo digest;
  - o segredo da aplicação: a esteira só lê os metadados, nunca o valor.
- **IAM:** a esteira cria só roles `quantum-<amb>-*`, e somente com o limite de permissões `quantum-limite-<amb>`. O limite também lista as actions por extenso: puxar imagem, logs, ler o segredo e os parâmetros do ambiente, métricas, X-Ray e a troca de tráfego do blue/green. A esteira não cria nem altera políticas gerenciadas, nem o próprio limite. `iam:PassRole` vale só para o ECS.
- **Service-linked roles** (ECS, ELB, RDS, Auto Scaling, CloudFront VPC origin): criadas no bootstrap, para a esteira não precisar de `iam:CreateServiceLinkedRole`.
- **Verificação automática:** `infra/verificar_politicas.py` reprova no CI qualquer action com curinga e qualquer `NotAction`. Com `--access-analyzer`, confere no IAM Access Analyzer se todas as actions existem.
- O ARN da role é uma *variable* do GitHub Environment (`AWS_ROLE_ARN`). Não é segredo, e nenhuma credencial da AWS fica no GitHub.

## Consequências
- Com a lista explícita, uma action que falte aparece como `AccessDenied` no `apply` da esteira. O ajuste é um PR no `infra/bootstrap`, aplicado por um administrador. Esse custo de manutenção foi aceito.
- Jobs sem `environment:` não conseguem credencial. O `plan` dos PRs roda com `environment: staging`; prod só com aprovação.
- Recriar o repositório muda o *sub*. Renomear não muda. O prefixo é a variável `github_sub_prefixo`.
- As criações do EC2 sem restrição por recurso permitiriam à role de staging criar recursos de rede sem a tag. Remover só é possível com a tag do ambiente, então uma role não apaga a rede da outra.

## Custo estimado
Nenhum (IAM não é cobrado).
