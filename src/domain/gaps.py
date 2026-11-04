"""Regras puras de deteccao de lacunas e conflitos."""
from src.domain.area import CLASSES_DA_BASE, Area, areas_da_classe
from src.domain.policy import LIMIARES
from src.domain.models import Evidence, Gap, GapType, Ticket


def detect_retrieval_gaps(evidencias: list[Evidence], limiar: float = LIMIARES.recuperacao_minima) -> list[Gap]:
    if not evidencias:
        return [Gap(tipo=GapType.AUSENTE, descricao="Nenhum caso semelhante foi recuperado da base.")]
    melhor = max(e.score for e in evidencias)
    if melhor < limiar:
        return [Gap(tipo=GapType.RECUPERACAO_FRACA,
                    descricao=f"Casos recuperados pouco semelhantes (melhor score {melhor:.2f} < {limiar:.2f}).")]
    return []


def detect_conflicts(ticket: Ticket, area: Area, evidencias: list[Evidence]) -> list[Gap]:
    gaps: list[Gap] = []
    informada = ticket.categoria_informada
    if informada:
        areas_informadas = areas_da_classe(informada)
        if areas_informadas and area not in areas_informadas:
            gaps.append(Gap(
                tipo=GapType.CONFLITANTE,
                descricao=f"O cliente indicou a categoria '{informada}', mas a analise aponta '{area.value}'."))
    if evidencias:
        coerentes = [e for e in evidencias if e.classe in CLASSES_DA_BASE[area]]
        if len(coerentes) * 2 < len(evidencias):
            classes = sorted({e.classe for e in evidencias})
            gaps.append(Gap(
                tipo=GapType.CONFLITANTE,
                descricao=("Os casos recuperados pertencem majoritariamente a outras classes "
                           f"({', '.join(classes)}), diferentes de '{area.value}'.")))
    return gaps
