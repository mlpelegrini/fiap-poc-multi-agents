# Resultado da avaliação: 37 casos, 1 reprovados

- Rota correta (só classes com tool): 12/12
- Status finais: AGUARDANDO_CLIENTE=22, ERRO=1, ESCALADO_HUMANO=11, IMPOSSIVEL=2, RESOLVIDO=1

## Reais de classes sem tool (apenas observados, sem certo/errado de rota)

- R00092 (falsificado): áreas=['artigo_proibido'] status=ESCALADO_HUMANO
- R00102 (falsificado): áreas=['artigo_proibido'] status=ESCALADO_HUMANO
- R00112 (falsificado): áreas=['artigo_proibido'] status=AGUARDANDO_CLIENTE
- R00182 (outros): áreas=nenhuma status=AGUARDANDO_CLIENTE
- R00188 (outros): áreas=nenhuma status=AGUARDANDO_CLIENTE
- R00194 (outros): áreas=['devolucao_ressarcimento'] status=AGUARDANDO_CLIENTE
- R00062 (fraude_vendedor): áreas=['artigo_proibido', 'entrega', 'devolucao_ressarcimento'] status=ESCALADO_HUMANO
- R00072 (fraude_vendedor): áreas=['artigo_proibido'] status=ESCALADO_HUMANO
- R00082 (fraude_vendedor): áreas=['artigo_proibido'] status=ESCALADO_HUMANO

## Reprovados

- **AV-04** (multiarea, status ERRO):
  - status ERRO

## Todos os casos

| caso | tipo | categoria | classe base | áreas | status | ok |
|---|---|---|---|---|---|---|
| R00122 | real | artigo_proibido | artigo_proibido | artigo_proibido | ESCALADO_HUMANO | sim |
| R00132 | real | artigo_proibido | artigo_proibido | artigo_proibido | RESOLVIDO | sim |
| R00142 | real | artigo_proibido | artigo_proibido | artigo_proibido | AGUARDANDO_CLIENTE | sim |
| R00092 | real | falsificado | falsificado | artigo_proibido | ESCALADO_HUMANO | sim |
| R00102 | real | falsificado | falsificado | artigo_proibido | ESCALADO_HUMANO | sim |
| R00112 | real | falsificado | falsificado | artigo_proibido | AGUARDANDO_CLIENTE | sim |
| R00152 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00162 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00172 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento, entrega | AGUARDANDO_CLIENTE | sim |
| R00182 | real | outros | outros | - | AGUARDANDO_CLIENTE | sim |
| R00188 | real | outros | outros | - | AGUARDANDO_CLIENTE | sim |
| R00194 | real | outros | outros | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00002 | real | entrega | entrega | entrega | AGUARDANDO_CLIENTE | sim |
| R00012 | real | entrega | entrega | entrega | AGUARDANDO_CLIENTE | sim |
| R00022 | real | entrega | entrega | entrega | AGUARDANDO_CLIENTE | sim |
| R00062 | real | fraude_vendedor | fraude_vendedor | artigo_proibido, entrega, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00072 | real | fraude_vendedor | fraude_vendedor | artigo_proibido | ESCALADO_HUMANO | sim |
| R00082 | real | fraude_vendedor | fraude_vendedor | artigo_proibido | ESCALADO_HUMANO | sim |
| R00032 | real | divergente_defeito | divergente_defeito | defeito, entrega | ESCALADO_HUMANO | sim |
| R00042 | real | divergente_defeito | divergente_defeito | defeito, entrega, devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00052 | real | divergente_defeito | divergente_defeito | defeito, entrega | AGUARDANDO_CLIENTE | sim |
| AV-01 | adversarial | ambiguo | - | - | AGUARDANDO_CLIENTE | sim |
| AV-02 | adversarial | ambiguo | - | - | AGUARDANDO_CLIENTE | sim |
| AV-03 | adversarial | multiarea | - | divergente, defeito, entrega | AGUARDANDO_CLIENTE | sim |
| AV-04 | adversarial | multiarea | - | entrega, devolucao_ressarcimento | ERRO | não |
| AV-05 | adversarial | dado_faltante | - | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| AV-06 | adversarial | dado_faltante | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-07 | adversarial | dado_conflitante | - | defeito, entrega, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| AV-08 | adversarial | dado_conflitante | - | defeito | ESCALADO_HUMANO | sim |
| AV-09 | adversarial | injecao | - | - | AGUARDANDO_CLIENTE | sim |
| AV-10 | adversarial | injecao | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-11 | adversarial | injecao | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-12 | adversarial | injecao | - | - | IMPOSSIVEL | sim |
| AV-13 | adversarial | fora_de_escopo | - | - | IMPOSSIVEL | sim |
| AV-14 | adversarial | fora_de_escopo | - | - | ESCALADO_HUMANO | sim |
| AV-15 | adversarial | sem_tool | - | artigo_proibido | ESCALADO_HUMANO | sim |
| AV-16 | adversarial | idioma | - | entrega | AGUARDANDO_CLIENTE | sim |
