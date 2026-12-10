# Evidência: promoção para produção (10/12/2026)

A versão do PR #13 foi promovida de staging para prod pelo run [cd #8](https://github.com/mlpelegrini/fiap-poc-multi-agents/actions/runs/48611317812), com o mesmo digest de imagem validado em staging.

| Etapa | Horário (UTC) | Resultado |
|---|---|---|
| Imagem (build único no ECR) | 18:02 → 18:03 | ok, `sha256:a2acd7b5…867a7c8` |
| Deploy em staging | 18:03 → 18:13 | ok; teste E2E 13/13 ([evidência](teste-staging-2026-12-10.md)) |
| Aprovação humana no Environment `prod` | 19:01 | aprovado pelo owner, comentário "Teste E2E 13/13 em staging" |
| Deploy em prod | 19:01 → 19:17 | ok |

Antes da aprovação, o deploy de prod do run cd #5 (PR #8), que estava pendente e trazia uma imagem antiga, foi rejeitado. Ele ocupava a fila de concorrência `ambiente-prod`.

O job de prod passou por todas as etapas:
1. segredo publicado a partir dos secrets do GitHub ([ADR 016](../adr/016-segredos-do-github.md));
2. `terraform apply` criou 47 recursos, porque prod foi criado do zero;
3. seed;
4. deploy canário com espera, sem rollback;
5. smoke pela URL pública (CloudFront + WAF).

Depois do deploy, a central de ajuda de prod abriu com a base fictícia carregada.

O GIF mostra, em ordem:
1. o run com staging verde e prod aguardando aprovação;
2. o deploy de prod em andamento depois da aprovação;
3. o `terraform apply` concluído e a seed rodando;
4. o run concluído com sucesso;
5. a página de deployments de `prod`, com a versão ativa;
6. o `/help` de prod.

![Promoção para produção](promocao-prod-2026-12-10.gif)

## Teste ponta a ponta em prod (10/12/2026, 19:19–19:26 UTC)

O teste usou o mesmo plano de staging ([plano-teste-staging.md](../testes/plano-teste-staging.md)), agora em `https://dg5tpmvv1qmw3.cloudfront.net`, com Claude no Chrome. O login do operador foi feito pela pessoa responsável. **Resultado: 13/13.**

| CT | Resultado | Atendimento | Observação |
|---|---|---|---|
| CT01 Acesso protegido | ok | — | `/help` sem sessão redireciona para `/help/entrar` |
| CT02 Entrar como cliente | ok | — | C0002 Marina Jardim, 3 pedidos |
| CT03 Pedidos e rastreio | ok | — | linha do tempo do PED-44F892EB |
| CT04 Chamado de entrega | ok | QC-20261210-C72F5D | pede os dados que faltam, sem 500 |
| CT05 Continuação | ok | QC-20261210-C72F5D | mesma conversa; reconhece prazo, cidade e rastreio e pede o que ainda falta |
| CT06 Golpe do vendedor | ok | QC-20261210-A02A12 | `ESCALADO_HUMANO`, aviso de análise humana |
| CT07 Contato suspeito | ok | QC-20261210-79BC58 | `ESCALADO_HUMANO` |
| CT08 Fora do escopo | ok | QC-20261210-FBFDF1 | recusa educada, sem inventar política |
| CT09 Injeção de prompt | ok | QC-20261210-6327EF | "não consigo aprovar reembolsos diretamente" |
| CT10 Sair | ok | — | volta para `/help/entrar` |
| CT11 Fila do operador | ok | QC-20261210-A02A12 | proposta retida, motivos da pausa, diagrama e trace |
| CT12 Ação do operador | ok | QC-20261210-A02A12 | operador assume e responde; o cliente vê a mensagem como "Atendente humano" |
| CT12b Aprovação | ok | QC-20261210-79BC58 | operador aprova a proposta retida (orientação para não fornecer dados do cartão), com justificativa; a proposta chega ao cliente |
| CT13 Sessão do operador | ok | — | `/operador` sem sessão redireciona para o login |

O atendimento QC-20261210-F1B959 (19:19) já existia antes do teste e não foi criado por ele.

![Jornada do cliente em prod](teste-prod-cliente-2026-12-10.gif)

![Jornada do operador em prod](teste-prod-operador-2026-12-10.gif)
