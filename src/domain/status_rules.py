from src.domain.models import GapType
from src.domain.parecer import Parecer
from src.domain.status import TicketStatus as S

# Do pior para o melhor: o pior caso entre as areas define o status do ticket.
_PRECEDENCIA = [S.ERRO, S.ESCALADO_HUMANO, S.IMPOSSIVEL, S.AGUARDANDO_CLIENTE, S.RESOLVIDO]


def consolidate_status(pareceres: list[Parecer]) -> S:
    if not pareceres:
        return S.ERRO
    if any(g.tipo is GapType.ERRO for p in pareceres for g in p.gaps):
        return S.ERRO
    presentes = {p.status_sugerido for p in pareceres}
    return next(s for s in _PRECEDENCIA if s in presentes)


def validate_transition(origem: S, destino: S) -> None:
    if origem.is_final:
        raise ValueError(f"status final {origem.value} nao pode mudar")
    if destino is S.EM_ANALISE:
        raise ValueError("EM_ANALISE e apenas o estado inicial")


def pior_de(a: S, b: S) -> S:
    """O pior dos dois status segundo a precedencia (ERRO e o pior)."""
    return min(a, b, key=_PRECEDENCIA.index)
