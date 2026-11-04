"""O MESMO conjunto do contrato de TracePort (fake e JSONL), agora contra o adaptador SQLite, + propriedades do SQLite."""
import threading

import pytest

from src.adapters.sqlite_trace import SqliteTrace
from tests.contract.test_trace_contract import *  # noqa: F401,F403  (reaproveita os testes do contrato)
from tests.contract.test_trace_contract import ev


@pytest.fixture
def trace(tmp_path):          # sobrescreve a fixture importada: aqui o adaptador sob teste e o SQLite
    return SqliteTrace(tmp_path / "t.db")


def test_eventos_persistem_entre_instancias(tmp_path):
    SqliteTrace(tmp_path / "t.db").record(ev("T9", etapa="status_final"))
    assert [e.etapa for e in SqliteTrace(tmp_path / "t.db").read("T9")] == ["status_final"]


def test_gravacoes_concorrentes_nao_perdem_nem_misturam_eventos(tmp_path):
    t = SqliteTrace(tmp_path / "t.db")

    def grava(k):
        for i in range(20):
            t.record(ev(f"T{k}", etapa=f"e{i}", execucao=f"x{k}"))
    ts = [threading.Thread(target=grava, args=(k,)) for k in range(6)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    for k in range(6):
        assert [e.etapa for e in t.read(f"T{k}")] == [f"e{i}" for i in range(20)]     # ordem por chamado preservada


def test_ticket_id_com_aspas_e_sql_e_tratado_como_dado(tmp_path):
    t = SqliteTrace(tmp_path / "t.db")
    t.record(ev("x'; drop table trace_eventos; --"))
    assert len(t.read("x'; drop table trace_eventos; --")) == 1 and t.read("outro") == []
