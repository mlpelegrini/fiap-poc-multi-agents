"""Politica minima so para testes; NUNCA usada em producao (a real vem de data/politicas/*.md)."""
from src.domain.area import Area
from src.domain.politica import RegraAplicada, RegraPolitica

REGRA = RegraPolitica(id="POL-TESTE-01", area=Area.ENTREGA, titulo="Regra de teste",
                      texto="Atraso confirmado permite reenvio ou reembolso; o cliente escolhe em ate 7 dias.")

POLITICA_TESTE: dict[Area, list[RegraPolitica]] = {a: [REGRA.model_copy(update={"area": a})] for a in Area}

APLICADA = RegraAplicada(regra=REGRA, como_se_aplica="O atraso relatado esta confirmado, entao vale reenvio ou reembolso.")

# como o modelo cita uma regra na tool emitir_parecer
CITACAO = {"id": "POL-TESTE-01", "como_se_aplica": "O atraso relatado esta confirmado, entao vale reenvio ou reembolso."}
