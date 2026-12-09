"""Trace auditavel em SQLite (uma linha por evento, JSON completo). Fonte do trace exibido ao operador."""
import sqlite3
from contextlib import closing
from pathlib import Path

from src.adapters.sqlite_db import abrir, migrar
from src.domain.errors import TraceError
from src.ports.trace import TraceEvent


class SqliteTrace:
    def __init__(self, caminho: Path | str):
        self._caminho = caminho
        migrar(caminho)

    def record(self, event: TraceEvent) -> None:
        try:
            with closing(abrir(self._caminho)) as con:
                con.execute(
                    "insert into trace_eventos(ticket_id, execucao, ts, agente, etapa, evento_json) values(?,?,?,?,?,?)",
                    (event.ticket_id, event.execucao, event.ts, event.agente, event.etapa, event.model_dump_json()))
        except sqlite3.Error as e:
            raise TraceError(f"nao foi possivel gravar o trace de {event.ticket_id}: {e}") from e

    def read(self, ticket_id: str) -> list[TraceEvent]:
        try:
            with closing(abrir(self._caminho)) as con:
                linhas = con.execute("select evento_json from trace_eventos where ticket_id=? order by id",
                                     (ticket_id,)).fetchall()
        except sqlite3.Error as e:
            raise TraceError(f"nao foi possivel ler o trace de {ticket_id}: {e}") from e
        try:
            return [TraceEvent.model_validate_json(r["evento_json"]) for r in linhas]
        except ValueError as e:
            raise TraceError(f"trace de {ticket_id} corrompido: {e}") from e
