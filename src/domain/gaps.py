"""Regras puras de deteccao de lacunas e conflitos."""
from src.domain.area import CLASSES_DA_BASE, Area, areas_da_classe
from src.domain.models import Evidence, Gap, GapType, Ticket
from src.domain.policy import LIMIARES


def detect_retrieval_gaps(evidencias: list[Evidence], limiar: float = LIMIARES.recuperacao_minima) -> list[Gap]:
    if not evidencias:
        return [Gap(tipo=GapType.AUSENTE, descricao="Nenhum caso semelhante foi recuperado da base.")]
    melhor = max(e.score for e in evidencias)
    if melhor < limiar:
        return [Gap(tipo=GapType.RECUPERACAO_FRACA,
                    descricao=f"Casos recuperados pouco semelhantes (melhor score {melhor:.2f} < {limiar:.2f}).")]
    return []


def conflitos_do_roteamento(ticket: Ticket, areas: list[Area], evidencias: list[Evidence]) -> list[Gap]:
    """Contradicoes entre a rota escolhida pelo classificador e as outras fontes, verificadas UMA vez por chamado
    contra o CONJUNTO de areas roteadas (antes era por area, o que gerava conflito garantido em chamados multiarea).

    - categoria informada pelo cliente que nenhuma area da rota cobre;
    - caso mais parecido da base (busca sem filtro) registrado em assunto fora da rota.
    """
    if not areas:
        return []
    gaps: list[Gap] = []
    rota = ", ".join(f"'{a.value}'" for a in areas)
    informada = ticket.categoria_informada
    if informada:
        areas_informadas = areas_da_classe(informada)
        if areas_informadas and not areas_informadas & set(areas):
            gaps.append(Gap(tipo=GapType.CONFLITANTE,
                            descricao=f"O cliente indicou a categoria '{informada}', mas a analise apontou {rota}."))
    # Criterio: o caso MAIS parecido (1o da ordem de relevancia) fora da rota. Medido em leave-one-out na base
    # inteira: 7% de falso conflito com rota correta e 98% de deteccao de assunto sem area; a maioria dos 5
    # vizinhos dava 15% e 89%. Preferimos detectar (fraude/falsificado) a evitar uma revisao humana a mais.
    cobertas = frozenset().union(*(CLASSES_DA_BASE[a] for a in areas))
    if evidencias and evidencias[0].classe not in cobertas:
        gaps.append(Gap(tipo=GapType.CONFLITANTE, descricao=(
            f"O caso mais parecido da base foi registrado em outro assunto ('{evidencias[0].classe}'), "
            f"diferente do escolhido ({rota}).")))
    return gaps
