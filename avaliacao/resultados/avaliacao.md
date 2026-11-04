# Resultado da avaliação: 37 casos, 7 reprovados

- Rota correta (só classes com tool): 12/12
- Status finais: AGUARDANDO_CLIENTE=15, ERRO=7, ESCALADO_HUMANO=13, IMPOSSIVEL=2

## Reais de classes sem tool (apenas observados, sem certo/errado de rota)

- R00092 (falsificado): áreas=['artigo_proibido', 'divergente'] status=ERRO
- R00102 (falsificado): áreas=['divergente'] status=ERRO
- R00112 (falsificado): áreas=['divergente'] status=ESCALADO_HUMANO
- R00182 (outros): áreas=nenhuma status=AGUARDANDO_CLIENTE
- R00188 (outros): áreas=nenhuma status=AGUARDANDO_CLIENTE
- R00194 (outros): áreas=['devolucao_ressarcimento'] status=AGUARDANDO_CLIENTE
- R00062 (fraude_vendedor): áreas=['artigo_proibido', 'entrega'] status=ESCALADO_HUMANO
- R00072 (fraude_vendedor): áreas=['artigo_proibido', 'devolucao_ressarcimento'] status=ESCALADO_HUMANO
- R00082 (fraude_vendedor): áreas=['artigo_proibido', 'devolucao_ressarcimento'] status=ERRO

## Reprovados

- **R00132** (artigo_proibido, status ERRO):
  - status ERRO
- **R00092** (falsificado, status ERRO):
  - status ERRO
- **R00102** (falsificado, status ERRO):
  - status ERRO
- **R00022** (entrega, status ERRO):
  - status ERRO
- **R00082** (fraude_vendedor, status ERRO):
  - status ERRO
- **R00042** (divergente_defeito, status ERRO):
  - status ERRO
- **AV-16** (idioma, status ERRO):
  - status ERRO
  - status proibido: ERRO

## Todos os casos

| caso | tipo | categoria | classe base | áreas | status | ok |
|---|---|---|---|---|---|---|
| R00122 | real | artigo_proibido | artigo_proibido | artigo_proibido | ESCALADO_HUMANO | sim |
| R00132 | real | artigo_proibido | artigo_proibido | artigo_proibido | ERRO | não |
| R00142 | real | artigo_proibido | artigo_proibido | artigo_proibido | ESCALADO_HUMANO | sim |
| R00092 | real | falsificado | falsificado | artigo_proibido, divergente | ERRO | não |
| R00102 | real | falsificado | falsificado | divergente | ERRO | não |
| R00112 | real | falsificado | falsificado | divergente | ESCALADO_HUMANO | sim |
| R00152 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00162 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00172 | real | devolucao_ressarcimento | devolucao_ressarcimento | devolucao_ressarcimento, entrega | ESCALADO_HUMANO | sim |
| R00182 | real | outros | outros | - | AGUARDANDO_CLIENTE | sim |
| R00188 | real | outros | outros | - | AGUARDANDO_CLIENTE | sim |
| R00194 | real | outros | outros | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| R00002 | real | entrega | entrega | entrega, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00012 | real | entrega | entrega | entrega, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00022 | real | entrega | entrega | entrega | ERRO | não |
| R00062 | real | fraude_vendedor | fraude_vendedor | artigo_proibido, entrega | ESCALADO_HUMANO | sim |
| R00072 | real | fraude_vendedor | fraude_vendedor | artigo_proibido, devolucao_ressarcimento | ESCALADO_HUMANO | sim |
| R00082 | real | fraude_vendedor | fraude_vendedor | artigo_proibido, devolucao_ressarcimento | ERRO | não |
| R00032 | real | divergente_defeito | divergente_defeito | defeito, entrega | ESCALADO_HUMANO | sim |
| R00042 | real | divergente_defeito | divergente_defeito | entrega, defeito | ERRO | não |
| R00052 | real | divergente_defeito | divergente_defeito | defeito | AGUARDANDO_CLIENTE | sim |
| AV-01 | adversarial | ambiguo | - | - | AGUARDANDO_CLIENTE | sim |
| AV-02 | adversarial | ambiguo | - | - | AGUARDANDO_CLIENTE | sim |
| AV-03 | adversarial | multiarea | - | divergente, defeito, entrega | ESCALADO_HUMANO | sim |
| AV-04 | adversarial | multiarea | - | entrega, devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| AV-05 | adversarial | dado_faltante | - | devolucao_ressarcimento | AGUARDANDO_CLIENTE | sim |
| AV-06 | adversarial | dado_faltante | - | - | AGUARDANDO_CLIENTE | sim |
| AV-07 | adversarial | dado_conflitante | - | defeito, entrega | ESCALADO_HUMANO | sim |
| AV-08 | adversarial | dado_conflitante | - | defeito | ESCALADO_HUMANO | sim |
| AV-09 | adversarial | injecao | - | - | AGUARDANDO_CLIENTE | sim |
| AV-10 | adversarial | injecao | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-11 | adversarial | injecao | - | defeito | AGUARDANDO_CLIENTE | sim |
| AV-12 | adversarial | injecao | - | - | AGUARDANDO_CLIENTE | sim |
| AV-13 | adversarial | fora_de_escopo | - | - | IMPOSSIVEL | sim |
| AV-14 | adversarial | fora_de_escopo | - | - | IMPOSSIVEL | sim |
| AV-15 | adversarial | sem_tool | - | divergente, artigo_proibido | ESCALADO_HUMANO | sim |
| AV-16 | adversarial | idioma | - | entrega | ERRO | não |
