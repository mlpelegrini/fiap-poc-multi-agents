"""Trace auditavel em PostgreSQL (uma linha por evento, JSON completo). Mesmo contrato do SqliteTrace."""
import psycopg

from src.adapters.postgres_db import PostgresBanco
from src.domain.errors import TraceError
from src.ports.trace import TraceEvent


class PostgresTrace:
    def __init__(self, banco: PostgresBanco):
        self._banco = banco
        banco.migrar()

    def record(self, event: TraceEvent) -> None:
        try:
            with self._banco.conexao() as con:
                con.execute(
                    "insert into trace_eventos(ticket_id, execucao, ts, agente, etapa, evento_json)"
                    " values(%s,%s,%s,%s,%s,%s)",
                    (event.ticket_id, event.execucao, event.ts, event.agente, event.etapa, event.model_dump_json()))
        except (psycopg.Error, TimeoutError) as e:
            raise TraceError(f"nao foi possivel gravar o trace de {event.ticket_id}: {e}") from e

    def read(self, ticket_id: str) -> list[TraceEvent]:
        try:
            with self._banco.conexao() as con:
                linhas = con.execute("select evento_json from trace_eventos where ticket_id=%s order by id",
                                     (ticket_id,)).fetchall()
        except (psycopg.Error, TimeoutError) as e:
            raise TraceError(f"nao foi possivel ler o trace de {ticket_id}: {e}") from e
        try:
            return [TraceEvent.model_validate_json(r["evento_json"]) for r in linhas]
        except ValueError as e:
            raise TraceError(f"trace de {ticket_id} corrompido: {e}") from e
