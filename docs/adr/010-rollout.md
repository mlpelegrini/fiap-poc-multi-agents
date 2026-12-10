# ADR 010 — Rollout: promoção com aprovação e canário nativo do ECS com rollback por alarme

- **Status:** Aceito (10/12/2026)
- **Etapa:** 4

## Contexto
Uma mudança no agente (prompt, política, modelo, versão de subagente) só chega à `main` depois de passar pelo agent gate. O gate mede a qualidade num conjunto fixo de casos, mas não pega falhas que só aparecem com tráfego real: latência, erro de integração, configuração do ambiente. O enunciado pede uma estratégia de rollout documentada e dá bônus por implementá-la. O ECS passou a oferecer, nativamente, deploys BLUE_GREEN, CANARY e LINEAR com rollback por alarmes do CloudWatch.

## Opções
- **(a) Rolling update com circuit breaker.** Troca as tasks aos poucos e volta se as novas não ficarem saudáveis. Não divide o tráfego por porcentagem e não volta por alarme de negócio.
- **(b) Blue/green nativo do ECS.** A versão nova sobe inteira ao lado da atual e o tráfego muda de uma vez. A anterior fica de prontidão durante a espera (*bake*), e o rollback é instantâneo.
- **(c) Canário nativo do ECS.** Como o (b), mas primeiro só uma parcela do tráfego vai para a versão nova, por alguns minutos. Se os alarmes ficarem quietos, vai 100%, e a anterior ainda fica de prontidão.
- **(d) Canário *sticky* por atendimento, com HITL forçado na versão nova.** Uma conversa inteira fica numa versão, e toda resposta do canário passa por um humano. É o mais seguro para um agente que conversa, mas exige roteamento por atendimento na aplicação, uma mudança no núcleo.
- **(e) Shadow.** A versão nova recebe cópia do tráfego e não responde ao cliente. Mede sem risco, mas dobra o custo de LLM.

## Decisão
Implementamos a **(c)** nos dois ambientes, com a promoção do ADR 015:
1. **Staging:** cada merge na `main` vai automaticamente, com canário e espera.
2. **Prod:** recebe o **mesmo digest**, só depois de **aprovação humana** no GitHub Environment `prod`.
3. **No ECS:**
   1. a versão nova sobe inteira no target group livre (`azul`/`verde`);
   2. recebe **10%** do tráfego por **3 minutos**;
   3. passa a **100%**, e a anterior fica **3 minutos** de prontidão.
4. **Rollback automático** em qualquer fase, sem intervenção, quando:
   - um dos alarmes dispara: 5xx da aplicação ou 5xx do ALB, ≥ 5 por minuto; ou
   - as tasks novas não ficam saudáveis (circuit breaker).
5. **O `implantar.yml` reprova o job** se, ao fim, o serviço estiver numa task definition diferente da aplicada. Ou seja, um rollback aparece como falha visível no GitHub.

As opções (d) e (e) ficam documentadas como evolução (etapa 8, opcional). A (d) precisa de aprovação para mudar o núcleo.

## Consequências
- **O canário do ECS é por requisição, não por atendimento.** Durante os 3 minutos, uma mesma conversa pode ter mensagens respondidas por versões diferentes. O estado fica no PostgreSQL, compartilhado, então a conversa continua consistente. O que pode variar é o estilo da resposta.
- **Os alarmes medem falha técnica (5xx), não qualidade da resposta.** A qualidade é responsabilidade do agent gate antes do merge. Na etapa 6, métricas de negócio (taxa de `ERRO`, escaladas) podem entrar como alarme de rollback.
- **Tempo de deploy:** cada deploy leva de 6 a 10 minutos a mais (canário + espera). O `implantar.yml` espera até 30 minutos.
- **Os parâmetros são variáveis** do Terraform (`estrategia`, `canario_percentual`, `canario_minutos`, `espera_minutos`, `alarme_5xx_por_minuto`). `estrategia = "BLUE_GREEN"` ou `"ROLLING"` troca a estratégia sem mexer no código.

## Custo estimado
Durante o deploy, duas versões rodam juntas por cerca de 10 minutos (≈ US$ 0,005 de Fargate). Dois alarmes do CloudWatch: US$ 0,20/mês.
