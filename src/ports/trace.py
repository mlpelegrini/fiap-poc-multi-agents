"""Porta do trace auditavel: um evento por passo do fluxo, por chamado."""
from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import BaseModel, Field

from src.ports.llm import ToolCall


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChunkTrace(BaseModel):
    """Trecho recuperado pelo RAG: id, score e o conteudo usado (trace e interno, nao vai ao usuario)."""
    id: str
    score: float
    texto: str
    linha_csv: int
    classe: str
    usado: bool = False  # citado no parecer


class TraceEvent(BaseModel):
    ts: str = Field(default_factory=_agora)
    execucao: str                       # distingue execucoes repetidas do mesmo chamado
    ticket_id: str
    agente: str                         # orquestrador | classificador | subagente:<area> | compositor
    etapa: str                          # ticket_recebido | classificacao | subagente | composicao | status_final
    entrada_projetada: dict[str, Any] = Field(default_factory=dict)
    tool_calls: list[ToolCall] = Field(default_factory=list)   # tool_use original do modelo
    chunks: list[ChunkTrace] = Field(default_factory=list)
    decisao: dict[str, Any] = Field(default_factory=dict)
    gaps: list[dict[str, str]] = Field(default_factory=list)
    status: str | None = None
    erros: list[str] = Field(default_factory=list)


class TracePort(Protocol):
    def record(self, event: TraceEvent) -> None: ...

    def read(self, ticket_id: str) -> list[TraceEvent]: ...
