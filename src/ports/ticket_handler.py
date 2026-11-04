"""Porta de entrada: o que qualquer interface (CLI, API, front) usa para atender um chamado."""
from typing import Protocol

from pydantic import BaseModel, Field

from src.domain.hitl import SinaisFluxo
from src.domain.models import Ticket
from src.domain.resposta import RespostaUsuario
from src.domain.status import TicketStatus


class TicketResult(BaseModel):
    """Resultado exposto as interfaces: resposta ao usuario + o minimo para auditar (sem estado interno)."""
    ticket_id: str
    execucao: str                       # liga o resultado aos eventos do trace
    status: TicketStatus
    areas: list[str] = Field(default_factory=list)   # areas acionadas pelo modelo (vazio: sem rota/erro)
    resposta: RespostaUsuario
    sinais: SinaisFluxo | None = None   # estado real do fluxo, para os criterios de pausa (HITL)


class TicketHandlerPort(Protocol):
    def handle(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> TicketResult: ...
