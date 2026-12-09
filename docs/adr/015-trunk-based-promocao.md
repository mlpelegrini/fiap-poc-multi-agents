# ADR 015 — Trunk-based com promoção por aprovação

- **Status:** Aceito (09/12/2026)
- **Etapa:** 3 (staging) e 4 (prod)

## Contexto
Toda mudança passa pelo agent gate e pelo CI no PR. Falta definir como ela chega a staging e a prod. Foi considerada uma branch por ambiente: merge na `staging` publica em staging, e merge de `staging` para `main` publica em prod.

## Opções
- **(a) Uma branch por ambiente.** O modelo mental é simples. Em troca:
  - a imagem de prod é reconstruída no segundo merge e não é exatamente a testada;
  - as branches divergem com hotfixes e *reverts*;
  - o agent gate, que é pago, roda duas vezes por mudança;
  - para GitOps, a recomendação da comunidade (Argo CD/Flux) é uma pasta por ambiente, não uma branch.
- **(b) Trunk-based com promoção.** Uma branch (`main`) e um artefato por commit (imagem por digest):
  - staging recebe tudo o que entra na `main`;
  - prod recebe o mesmo digest depois de aprovação manual no GitHub Environment `prod`.

## Decisão
Seguimos a **(b)**, decidida com o responsável em 09/12/2026.
- **`cd.yml`:** a imagem é construída uma vez, com tag igual ao SHA, no ECR com tags imutáveis. Em seguida vêm o deploy em staging, a seed e o *smoke* pela URL pública. Na etapa 4 entram a aprovação e o deploy em prod com o mesmo digest.
- **Aprovação de prod:** é a proteção nativa do Environment `prod`, com revisor obrigatório e deploy só da `main`. Ela só existe porque o repositório é público. O token da AWS de prod só é emitido depois da aprovação (ADR 013).
- **Configuração por ambiente:** em arquivos (`infra/ambientes/<amb>.tfvars` e, na etapa 5, `gitops/<amb>/`), não em branches.

## Consequências
- O que vai para prod é, byte a byte, o que passou por staging.
- Um merge na `main` religa o staging se ele estiver desligado (ADR 014). Mudanças só em documentação não disparam o deploy (`paths-ignore`).
- Opcional: uma *tag* de release por deploy aprovado em prod, para histórico de versões sem segunda branch.

## Custo estimado
Nenhum além dos ambientes. O gate roda uma vez por mudança.
