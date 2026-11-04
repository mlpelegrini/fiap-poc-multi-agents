"""Mesmo conjunto de testes contra o fake e o adaptador JSONL real."""
import pytest

from src.adapters.jsonl_trace import JsonlTrace
from src.ports.llm import ToolCall
from src.ports.trace import ChunkTrace, TraceEvent
from tests.fakes.trace import InMemoryTrace


@pytest.fixture(params=["fake", "jsonl"])
def trace(request, tmp_path):
    return InMemoryTrace() if request.param == "fake" else JsonlTrace(tmp_path / "traces")


def ev(ticket_id="T1", etapa="classificacao", **kw):
    base = dict(execucao="run1", ticket_id=ticket_id, agente="classificador", etapa=etapa)
    base.update(kw)
    return TraceEvent(**base)


def test_registra_e_le_na_mesma_ordem(trace):
    for etapa in ("ticket_recebido", "classificacao", "status_final"):
        trace.record(ev(etapa=etapa))
    assert [e.etapa for e in trace.read("T1")] == ["ticket_recebido", "classificacao", "status_final"]


def test_evento_tem_timestamp_utc_iso_e_preserva_todos_os_campos(trace):
    original = ev(
        etapa="subagente", agente="subagente:entrega",
        entrada_projetada={"texto": "Nao chegou: acentuacao e emoji 😀"},
        tool_calls=[ToolCall(id="c1", name="entrega", arguments={"confianca": 0.9})],
        chunks=[ChunkTrace(id="R1", score=0.71, texto="trecho com ç e ã", linha_csv=2,
                           classe="entrega", usado=True)],
        decisao={"status_sugerido": "RESOLVIDO"}, gaps=[{"tipo": "incompleto", "descricao": "d"}],
        status="RESOLVIDO", erros=["algo"])
    trace.record(original)
    lido = trace.read("T1")[0]
    assert lido == original and lido.ts.endswith("+00:00") and "T" in lido.ts
    assert lido.chunks[0].texto == "trecho com ç e ã"


def test_chamados_diferentes_nao_se_misturam(trace):
    trace.record(ev("A"))
    trace.record(ev("B", etapa="status_final"))
    assert [e.etapa for e in trace.read("A")] == ["classificacao"]
    assert [e.etapa for e in trace.read("B")] == ["status_final"]
    assert trace.read("inexistente") == []


def test_execucoes_repetidas_do_mesmo_chamado_se_acumulam_sem_sobrescrever(trace):
    trace.record(ev(execucao="r1"))
    trace.record(ev(execucao="r2"))
    assert [e.execucao for e in trace.read("T1")] == ["r1", "r2"]
