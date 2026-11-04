"""Composicao de traces (SQLite + JSONL) e publicacao de eventos a cada passo do trace."""
import logging

import pytest

from src.adapters.trace_composto import TraceComEventos, TraceComposto
from src.domain.errors import TraceError
from src.ports.trace import TraceEvent
from tests.fakes.eventos import EventosFake
from tests.fakes.trace import InMemoryTrace


def ev(ticket="QC-1", etapa="classificacao"):
    return TraceEvent(execucao="x", ticket_id=ticket, agente="classificador", etapa=etapa)


def test_composto_grava_em_todos_e_le_do_primeiro():
    a, b = InMemoryTrace(), InMemoryTrace()
    t = TraceComposto(a, b)
    t.record(ev())
    assert len(a.all) == len(b.all) == 1 and t.read("QC-1") == a.read("QC-1")


def test_falha_em_um_dos_destinos_nao_e_silenciada():
    class Quebrado:
        def record(self, e):
            raise TraceError("disco cheio")

        def read(self, i):
            return []
    ok = InMemoryTrace()
    with pytest.raises(TraceError, match="disco cheio"):
        TraceComposto(ok, Quebrado()).record(ev())
    assert len(ok.all) == 1            # o destino que funcionou manteve o evento


def test_trace_com_eventos_publica_um_evento_trace_por_passo_sem_dados_internos_no_payload():
    base, bus = InMemoryTrace(), EventosFake()
    t = TraceComEventos(base, bus)
    t.record(ev("QC-1", "classificacao"))
    (e,) = bus.desde(0)
    assert (e.atendimento_id, e.tipo) == ("QC-1", "trace") and e.dados == {"etapa": "classificacao", "agente": "classificador"}
    assert len(base.read("QC-1")) == 1


def test_falha_ao_notificar_nao_perde_o_trace_nem_derruba_o_fluxo_mas_e_registrada(caplog):
    class BusQuebrado(EventosFake):
        def publicar(self, *a, **k):
            raise RuntimeError("notificador fora")
    base = InMemoryTrace()
    with caplog.at_level(logging.WARNING):
        TraceComEventos(base, BusQuebrado()).record(ev())
    assert len(base.all) == 1 and "notificador fora" in caplog.text


def test_leitura_e_delegada():
    base = InMemoryTrace()
    base.record(ev("A"))
    assert TraceComEventos(base, EventosFake()).read("A") == base.read("A")
