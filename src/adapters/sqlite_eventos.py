"""Eventos em tempo real sobre SQLite: persistidos (retomada por id) + Condition que acorda os assinantes
do mesmo processo; um poll curto cobre escritas feitas por outro processo."""
import json
import threading
import time
from collections.abc import Collection
from contextlib import closing
from pathlib import Path
from typing import Any

from src.adapters.sqlite_db import abrir
from src.ports.eventos import EventoUI

_CONDICOES: dict[str, threading.Condition] = {}
_TRAVA = threading.Lock()
_POLL = 0.2


def _condicao(caminho: str) -> threading.Condition:
    with _TRAVA:
        return _CONDICOES.setdefault(caminho, threading.Condition())


class SqliteEventos:
    def __init__(self, caminho: Path | str):
        self._caminho = str(caminho)
        self._cond = _condicao(self._caminho)

    def publicar(self, atendimento_id: str, tipo: str, dados: dict[str, Any]) -> EventoUI:
        ev = EventoUI(id=0, atendimento_id=atendimento_id, tipo=tipo, dados=dict(dados))
        with closing(abrir(self._caminho)) as con:
            cur = con.execute("insert into eventos_ui(atendimento_id, tipo, dados_json, ts) values(?,?,?,?)",
                              (atendimento_id, tipo, json.dumps(ev.dados, ensure_ascii=False), ev.ts))
        with self._cond:
            self._cond.notify_all()
        return ev.model_copy(update={"id": cur.lastrowid})

    def _consulta(self, ultimo_id: int, atendimento_id: str | None, tipos: Collection[str] | None,
                  limite: int | None = None) -> tuple[str, list[Any]]:
        sql, args = "select * from eventos_ui where id > ?", [ultimo_id]
        if atendimento_id is not None:
            sql, args = sql + " and atendimento_id = ?", args + [atendimento_id]
        if tipos is not None:
            tipos = list(tipos)
            sql, args = sql + f" and tipo in ({','.join('?' * len(tipos))})", args + tipos
        sql += " order by id" + (f" limit {int(limite)}" if limite else "")
        return sql, args

    def desde(self, ultimo_id: int, atendimento_id: str | None = None,
              tipos: Collection[str] | None = None) -> list[EventoUI]:
        sql, args = self._consulta(ultimo_id, atendimento_id, tipos)
        with closing(abrir(self._caminho)) as con:
            return [EventoUI(id=r["id"], atendimento_id=r["atendimento_id"], tipo=r["tipo"],
                             dados=json.loads(r["dados_json"]), ts=r["ts"]) for r in con.execute(sql, args)]

    def _ha_novo(self, ultimo_id, atendimento_id, tipos) -> bool:
        sql, args = self._consulta(ultimo_id, atendimento_id, tipos, limite=1)
        with closing(abrir(self._caminho)) as con:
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
