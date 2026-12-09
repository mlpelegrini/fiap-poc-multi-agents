"""Eventos em tempo real sobre PostgreSQL (ADR 005): persistidos com id crescente, retomada por Last-Event-ID.

Quem publica no mesmo processo acorda os assinantes pela Condition do banco; entre tasks, um poll curto.
A publicacao e serializada por advisory lock: sem isso, duas transacoes podem COMMITAR ids fora de ordem
(o 8 visivel antes do 7) e um assinante que ja leu o 8 nunca veria o 7.
"""
import json
import time
from collections.abc import Collection
from typing import Any

from src.adapters.postgres_db import TRAVA_EVENTOS, PostgresBanco
from src.ports.eventos import EventoUI

_POLL = 0.2


class PostgresEventos:
    def __init__(self, banco: PostgresBanco):
        self._banco = banco
        self._cond = banco.condicao

    def publicar(self, atendimento_id: str, tipo: str, dados: dict[str, Any]) -> EventoUI:
        ev = EventoUI(id=0, atendimento_id=atendimento_id, tipo=tipo, dados=dict(dados))
        with self._banco.conexao() as con:
            con.execute("select pg_advisory_xact_lock(%s)", (TRAVA_EVENTOS,))
            r = con.execute("insert into eventos_ui(atendimento_id, tipo, dados_json, ts) values(%s,%s,%s,%s)"
                            " returning id", (atendimento_id, tipo, json.dumps(ev.dados, ensure_ascii=False), ev.ts)
                            ).fetchone()
        with self._cond:
            self._cond.notify_all()
        return ev.model_copy(update={"id": r["id"]})

    def _consulta(self, ultimo_id: int, atendimento_id: str | None, tipos: Collection[str] | None,
                  limite: int | None = None) -> tuple[str, list[Any]]:
        sql, args = "select * from eventos_ui where id > %s", [ultimo_id]
        if atendimento_id is not None:
            sql, args = sql + " and atendimento_id = %s", args + [atendimento_id]
        if tipos is not None:
            sql, args = sql + " and tipo = any(%s)", args + [list(tipos)]
        sql += " order by id" + (f" limit {int(limite)}" if limite else "")
        return sql, args

    def desde(self, ultimo_id: int, atendimento_id: str | None = None,
              tipos: Collection[str] | None = None) -> list[EventoUI]:
        sql, args = self._consulta(ultimo_id, atendimento_id, tipos)
        with self._banco.conexao() as con:
            return [EventoUI(id=r["id"], atendimento_id=r["atendimento_id"], tipo=r["tipo"],
                             dados=json.loads(r["dados_json"]), ts=r["ts"]) for r in con.execute(sql, args)]

    def _ha_novo(self, ultimo_id, atendimento_id, tipos) -> bool:
        sql, args = self._consulta(ultimo_id, atendimento_id, tipos, limite=1)
        with self._banco.conexao() as con:
            return con.execute(sql, args).fetchone() is not None

    def aguardar(self, ultimo_id: int, timeout: float, atendimento_id: str | None = None,
                 tipos: Collection[str] | None = None) -> bool:
        fim = time.monotonic() + timeout
        while True:
            if self._ha_novo(ultimo_id, atendimento_id, tipos):
                return True
            restante = fim - time.monotonic()
            if restante <= 0:
                return False
            with self._cond:
                self._cond.wait(min(_POLL, restante))
