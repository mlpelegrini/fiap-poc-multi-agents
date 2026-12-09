"""O MESMO conjunto do contrato de TracePort, agora contra o adaptador PostgreSQL, + gravacao concorrente."""
import threading

import pytest

from tests.contract.test_trace_contract import *  # noqa: F401,F403  (reaproveita os testes do contrato)
from tests.contract.test_trace_contract import ev


@pytest.fixture
def trace(banco_pg):          # sobrescreve a fixture importada: aqui o adaptador sob teste e o PostgreSQL
    from src.adapters.postgres_trace import PostgresTrace
    return PostgresTrace(banco_pg)


def test_gravacoes_concorrentes_nao_perdem_nem_misturam_eventos(trace):
    def grava(k):
        for i in range(20):
            trace.record(ev(f"T{k}", etapa=f"e{i}", execucao=f"x{k}"))
    ts = [threading.Thread(target=grava, args=(k,)) for k in range(6)]
    [x.start() for x in ts]
    [x.join() for x in ts]
    for k in range(6):
        assert [e.etapa for e in trace.read(f"T{k}")] == [f"e{i}" for i in range(20)]


def test_ticket_id_com_aspas_e_sql_e_tratado_como_dado(trace):
    trace.record(ev("x'; drop table trace_eventos; --"))
    assert len(trace.read("x'; drop table trace_eventos; --")) == 1 and trace.read("outro") == []
