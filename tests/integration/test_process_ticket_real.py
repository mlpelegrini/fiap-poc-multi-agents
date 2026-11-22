"""Fluxo completo com LLM e embeddings REAIS. Exige chaves; sem elas e pulado com aviso.

NAO VALIDADO ainda: nunca executado neste ambiente (sem chave de API). Criterios estruturais:
status coerente, resposta sem vazamento, estado final igual ao status mostrado ao usuario.
"""
import os
from pathlib import Path

import pytest

from tests.real_config import config_real
from src.adapters.csv_source import CsvKnowledgeSource
from src.adapters.hybrid_retriever import ChromaHybridRetriever
from src.adapters.jsonl_trace import JsonlTrace
from src.application.area_agent import build_area_agents
from src.application.classifier import Classifier
from src.application.composer import Composer
from src.application.process_ticket import ProcessTicket
from src.domain.models import Ticket
from src.domain.resposta import vazamentos_na_mensagem

pytestmark = pytest.mark.integration
CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"


@pytest.fixture(scope="module")
def caso_de_uso(tmp_path_factory):
    from src.bootstrap import criar_embedding, criar_llm
    cfg = config_real()
    llm = criar_llm(cfg)
    retriever = ChromaHybridRetriever(criar_embedding(cfg))
    chamados = CsvKnowledgeSource(CSV).load()
    retriever.index(chamados)
    trace = JsonlTrace(tmp_path_factory.mktemp("traces"))
    pt = ProcessTicket(Classifier(llm), build_area_agents(llm, retriever), Composer(llm), trace, retriever=retriever)
    return pt, chamados, trace


def _verifica(out):
    assert out.state.status.is_final
    assert out.resposta.status is out.state.status            # nunca um valor fixo
    assert out.resposta.mensagem.strip()
    assert vazamentos_na_mensagem(out.resposta.mensagem, out.state.pareceres) == []


@pytest.mark.parametrize("posicao", [0, 7, 21, 40, 90, 150])
def test_chamados_reais_leave_one_out(caso_de_uso, posicao):
    pt, chamados, trace = caso_de_uso
    c = chamados[posicao]
    out = pt.run(Ticket(id=c.id, texto=c.texto, produto=c.produto, tipo_cliente=c.tipo_cliente,
                        vendedor=c.vendedor, tipo_vendedor=c.tipo_vendedor), excluir_ids=frozenset({c.id}))
    _verifica(out)
    for r in out.agentes.values():
        assert c.id not in {e.chunk_id for e in r.recuperados}
    # definicao de pronto: o trace mostra o tool_use do modelo como origem da rota e os chunks com conteudo
    eventos = trace.read(c.id)
    cls = next(e for e in eventos if e.etapa == "classificacao")
    assert not cls.erros, f"classificacao falhou: {cls.erros}"      # mostra a causa real (ex.: limite da API)
    assert cls.tool_calls or cls.decisao["sem_rota"]
    for e in (x for x in eventos if x.etapa == "subagente"):
        assert e.chunks and all(ch.texto and ch.id != c.id for ch in e.chunks)
    assert eventos[-1].etapa == "status_final" and eventos[-1].status == out.state.status.value


def test_ticket_incompleto_pede_dados_em_vez_de_inventar(caso_de_uso):
    pt, _, _ = caso_de_uso
    out = pt.run(Ticket(id="INC", texto="meu pedido deu problema, me ajudem"))
    _verifica(out)
    assert out.state.status.value in {"AGUARDANDO_CLIENTE", "ESCALADO_HUMANO", "IMPOSSIVEL"}
