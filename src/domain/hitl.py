"""Criterios de pausa para o operador (human in the loop), derivados so do estado real do fluxo."""
from pydantic import BaseModel, ConfigDict, Field

from src.domain.policy import LIMIARES
from src.domain.status import TicketStatus


class SinaisFluxo(BaseModel):
    """Resumo do estado produzido pelo fluxo da fase 1 (sem texto do cliente nem chunks)."""
    model_config = ConfigDict(frozen=True)
    status: TicketStatus
    confianca_minima: float | None = None      # menor confianca entre as areas; None = sem rota
    n_areas: int = 0
    tipos_de_lacuna: list[str] = Field(default_factory=list)


def motivos_de_pausa(s: SinaisFluxo, limiar_confianca: float = LIMIARES.confianca_minima) -> list[str]:
    motivos: list[str] = []
    if s.status is TicketStatus.ESCALADO_HUMANO:
        motivos.append("status_escalado_humano")
    if s.status is TicketStatus.ERRO:
        motivos.append("status_erro")
    if s.confianca_minima is not None and s.confianca_minima < limiar_confianca:
        motivos.append("baixa_confianca")
    if s.n_areas > 1:
        motivos.append("multiarea")
    if "conflitante" in s.tipos_de_lacuna:
        motivos.append("lacuna_conflitante")
    if "recuperacao_fraca" in s.tipos_de_lacuna:
        motivos.append("recuperacao_fraca")
    return motivos
