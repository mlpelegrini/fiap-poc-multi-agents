# ADR 013 — Acesso da esteira à AWS por OIDC, uma role por GitHub Environment

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3

## Contexto
A esteira precisa aplicar o Terraform e publicar imagens e tasks na AWS. As instruções da fase proíbem segredo em texto claro no repositório, em imagem, em variável de workflow ou em log. O repositório já usa o *sub* imutável do GitHub (`repo:mlpelegrini@67420291/fiap-amai@1446254288:...`), o mesmo da federação com a Anthropic.

## Opções
- **(a) Access key de um usuário IAM guardada em *secret* do GitHub.** É simples, mas é uma credencial de longa duração que precisa de rotação e que vaza se o *secret* vazar.
- **(b) OIDC do GitHub com `AssumeRoleWithWebIdentity`, uma role por ambiente, com a confiança presa ao `environment:<amb>` do *sub*.** A credencial é temporária (1 h), emitida por job. Prod herda a aprovação manual do GitHub Environment, que acontece antes de o token existir.
- **(c) OIDC com uma role só e a confiança em `ref:refs/heads/main`.** Fica mais curta, mas staging e prod passam a ter o mesmo poder, e a aprovação de prod deixa de proteger a credencial.

## Decisão
Seguimos a **(b)**.
- A confiança exige `aud = sts.amazonaws.com`, o *sub* exato `…:environment:<amb>` e `repository = mlpelegrini/fiap-amai`.
- Permissões: `PowerUserAccess`, que não dá IAM, mais uma política própria. Ela permite:
  - criar e alterar roles e políticas só com o prefixo `quantum-<amb>-`;
  - criar roles **somente** com o limite de permissões `PowerUserAccess`, para que a esteira não crie uma role mais poderosa que ela mesma;
  - `iam:PassRole` só para o ECS.
- A política própria também nega:
  - qualquer ação fora de `us-east-1`;
  - mudanças no Budget, no provedor OIDC e nas próprias roles da esteira.
- O ARN da role é uma *variable* do GitHub Environment (`AWS_ROLE_ARN`). Não é segredo, e nenhuma credencial da AWS fica no GitHub.

## Consequências
- Jobs sem `environment:` não conseguem credencial da AWS. O `terraform plan` dos PRs roda com `environment: staging`, sem aprovação; prod só roda com aprovação.
- Recriar o repositório muda o *sub* (os IDs). Renomear não muda. O prefixo é uma variável do bootstrap (`github_sub_prefixo`).
- `PowerUserAccess` é amplo dentro da região. Para o escopo da disciplina, a troca por políticas por serviço ficou documentada como melhoria.

## Custo estimado
Nenhum.
