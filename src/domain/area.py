from enum import Enum


class Area(str, Enum):
    """Areas de negocio; o valor e o nome da tool exposta ao classificador."""
    ARTIGO_PROIBIDO = "artigo_proibido"
    DEVOLUCAO_RESSARCIMENTO = "devolucao_ressarcimento"
    DIVERGENTE = "divergente"
    DEFEITO = "defeito"
    ENTREGA = "entrega"


# Classe(s) da base que correspondem a cada area. A base nao separa divergente de defeito.
CLASSES_DA_BASE: dict[Area, frozenset[str]] = {
    Area.ARTIGO_PROIBIDO: frozenset({"artigo_proibido"}),
    Area.DEVOLUCAO_RESSARCIMENTO: frozenset({"devolucao_ressarcimento"}),
    Area.DIVERGENTE: frozenset({"divergente_defeito"}),
    Area.DEFEITO: frozenset({"divergente_defeito"}),
    Area.ENTREGA: frozenset({"entrega"}),
}


def areas_da_classe(classe: str) -> frozenset[Area]:
    return frozenset(a for a, cs in CLASSES_DA_BASE.items() if classe in cs)
