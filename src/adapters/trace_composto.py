"""Composicao de traces: gravar em varios destinos (SQLite + JSONL) e notificar o tempo real a cada passo."""
import logging

from src.ports.eventos import EventosPort
from src.ports.trace import TraceEvent, TracePort

log = logging.getLogger(__name__)


class TraceComposto:
    """Grava em TODOS os destinos (a ordem importa: le do primeiro). Falha em qualquer um propaga: auditoria
    incompleta nunca e silenciosa."""

    def __init__(self, principal: TracePort, *outros: TracePort):
        self._todos = (principal, *outros)

    def record(self, event: TraceEvent) -> None:
        for t in self._todos:
            t.record(event)

    def read(self, ticket_id: str) -> list[TraceEvent]:
        return self._todos[0].read(ticket_id)


class TraceComEventos:
    """Depois de gravar o evento, avisa o tempo real (so etapa e agente: o conteudo fica no trace, nunca no barramento).
    Falha ao notificar NAO perde o trace nem derruba o atendimento: e registrada em log."""

    def __init__(self, base: TracePort, eventos: EventosPort):
        self._base, self._eventos = base, eventos

    def record(self, event: TraceEvent) -> None:
        self._base.record(event)
        try:
            self._eventos.publicar(event.ticket_id, "trace", {"etapa": event.etapa, "agente": event.agente})
        except Exception as e:  # noqa: BLE001
            log.warning("falha ao notificar evento de trace de %s: %s", event.ticket_id, e)

    def read(self, ticket_id: str) -> list[TraceEvent]:
        return self._base.read(ticket_id)
