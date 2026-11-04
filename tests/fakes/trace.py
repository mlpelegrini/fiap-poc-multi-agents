from src.ports.trace import TraceEvent


class InMemoryTrace:
    """Trace em memoria so para testes."""

    def __init__(self):
        self._events: list[TraceEvent] = []

    def record(self, event: TraceEvent) -> None:
        self._events.append(event.model_copy(deep=True))

    def read(self, ticket_id: str) -> list[TraceEvent]:
        return [e for e in self._events if e.ticket_id == ticket_id]

    @property
    def all(self) -> list[TraceEvent]:
        return list(self._events)
