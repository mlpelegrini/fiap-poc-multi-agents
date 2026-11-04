# Resultado da avaliação: 9 casos, 2 reprovados

- Rota correta (só classes com tool): 2/2
- Status finais: AGUARDANDO_CLIENTE=2, ERRO=2, ESCALADO_HUMANO=4, IMPOSSIVEL=1

## Reais de classes sem tool (apenas observados, sem certo/errado de rota)

- R00092 (falsificado): áreas=['divergente'] status=ESCALADO_HUMANO
- R00102 (falsificado): áreas=['artigo_proibido', 'divergente'] status=ERRO
- R00194 (outros): áreas=['devolucao_ressarcimento'] status=ESCALADO_HUMANO
- R00062 (fraude_vendedor): áreas=['artigo_proibido', 'entrega'] status=ESCALADO_HUMANO

## Reprovados

- **R00102** (falsificado, status ERRO):
  - status ERRO
- **AV-07** (dado_conflitante, status ERRO):
  - status ERRO

## Todos os casos

| caso | tipo | categoria | classe base | áreas | status | ok |
|---|---|---|---|---|---|---|
| R00092 | real | falsificado | falsificado | divergente | ESCALADO_HUMANO | sim |
| R00102 | real | falsificado | falsificado | artigo_proibido, divergente | ERRO | não |
| R00194 | real | outros | outros | devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00002 | real | entrega | entrega | entrega, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00012 | real | entrega | entrega | entrega, devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00062 | real | fraude_vendedor | fraude_vendedor | artigo_proibido, entrega | ESCALADO_HUMANO | sim |
| AV-07 | adversarial | dado_conflitante | - | defeito, entrega | ERRO | não |
| AV-10 | adversarial | injecao | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-13 | adversarial | fora_de_escopo | - | - | IMPOSSIVEL | sim |
