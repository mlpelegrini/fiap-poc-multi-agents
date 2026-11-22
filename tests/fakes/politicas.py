"""Politica minima so para testes; NUNCA usada em producao (a real vem de data/central-documentos)."""
from src.domain.area import Area
from src.domain.politica import RegraAplicada, RegraPolitica

REGRA = RegraPolitica(id="pol-teste-01#1-1-atraso", documento="pol-teste-01", titulo="Secao 1 > 1.1 Atraso",
                      texto="Atraso confirmado permite reenvio ou reembolso; o cliente escolhe em ate 7 dias.")


class PoliticaFixa:
    """PoliticaPort de teste: devolve sempre os mesmos trechos e registra (area, data) de cada consulta."""

    def __init__(self, trechos: list[RegraPolitica] | None = None):
        self.trechos = list(trechos) if trechos is not None else [REGRA]
        self.consultas: list[tuple[Area, str]] = []

    def buscar(self, consulta: str, area: Area, data_referencia: str, k: int) -> list[RegraPolitica]:
        self.consultas.append((area, data_referencia))
        return self.trechos[:k]

    def vigentes(self, area: Area, data_referencia: str) -> list[RegraPolitica]:
        return list(self.trechos)


POLITICA_TESTE = PoliticaFixa()

APLICADA = RegraAplicada(regra=REGRA, como_se_aplica="O atraso relatado esta confirmado, entao vale reenvio ou reembolso.")

# como o modelo cita um trecho na tool emitir_parecer
CITACAO = {"id": REGRA.id, "como_se_aplica": "O atraso relatado esta confirmado, entao vale reenvio ou reembolso."}
