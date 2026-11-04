from enum import Enum


class TicketStatus(str, Enum):
    EM_ANALISE = "EM_ANALISE"
    RESOLVIDO = "RESOLVIDO"
    AGUARDANDO_CLIENTE = "AGUARDANDO_CLIENTE"
    IMPOSSIVEL = "IMPOSSIVEL"
    ESCALADO_HUMANO = "ESCALADO_HUMANO"
    ERRO = "ERRO"

    @property
    def is_final(self) -> bool:
        return self is not TicketStatus.EM_ANALISE
