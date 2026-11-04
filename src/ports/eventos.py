"""Porta de notificacao em tempo real. Os eventos sao PERSISTIDOS (id crescente): o consumidor retoma de onde
parou (Last-Event-ID) e nada se perde se a conexao cair. O barramento so acorda quem esta esperando."""
from collections.abc import Collection
from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


class EventoUI(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int
    atendimento_id: str
    tipo: str                       # mensagem | status | digitando (cliente e operador) | trace | proposta (so operador)
    dados: dict[str, Any] = Field(default_factory=dict)
    ts: str = Field(default_factory=_agora)


class EventosPort(Protocol):
    def publicar(self, atendimento_id: str, tipo: str, dados: dict[str, Any]) -> EventoUI: ...

    def desde(self, ultimo_id: int, atendimento_id: str | None = None,
              tipos: Collection[str] | None = None) -> list[EventoUI]:
        """Eventos com id > ultimo_id, em ordem; `atendimento_id=None` e a visao do operador."""
        ...

    def aguardar(self, ultimo_id: int, timeout: float, atendimento_id: str | None = None,
                 tipos: Collection[str] | None = None) -> bool:
        """Bloqueia ate haver evento novo (com os mesmos filtros) ou estourar o timeout. True = ha evento novo."""
        ...


# Visibilidade: o cliente so recebe estes tipos (e so com ids/autor/status no payload); `trace` e `proposta` sao do operador.
TIPOS_DO_CLIENTE = frozenset({"mensagem", "status", "digitando"})
