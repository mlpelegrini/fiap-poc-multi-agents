"""Classificador -> subagente com RAG REAL (embeddings) e LLM REAL. Exige chaves; sem elas e pulado com aviso.

NAO VALIDADO ainda: nunca executado neste ambiente (sem chave de API). Os criterios sao estruturais
(parecer coerente e fundamentado), nao de acerto de conteudo.
"""
import os
from pathlib import Path

import pytest

from tests.real_config import config_real
from src.adapters.csv_source import CsvKnowledgeSource
from src.adapters.hybrid_retriever import ChromaHybridRetriever
from src.application.area_agent import build_area_agents
from src.application.classifier import Classifier
from src.domain.coherence import incoerencias_do_parecer
from src.domain.models import Ticket

pytestmark = pytest.mark.integration
CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"


@pytest.fixture(scope="module")
def sistema():
    from src.bootstrap import criar_embedding, criar_llm
    cfg = config_real()
    llm = criar_llm(cfg)
    retriever = ChromaHybridRetriever(criar_embedding(cfg))
    chamados = CsvKnowledgeSource(CSV).load()
    retriever.index(chamados)
    return Classifier(llm), build_area_agents(llm, retriever), chamados


@pytest.mark.parametrize("posicao", [0, 7, 21, 40])
def test_chamado_real_percorre_classificador_e_subagente_com_parecer_coerente(sistema, posicao):
    classifier, agentes, chamados = sistema
    c = chamados[posicao]
    t = Ticket(id=c.id, texto=c.texto, produto=c.produto, tipo_cliente=c.tipo_cliente,
              vendedor=c.vendedor, tipo_vendedor=c.tipo_vendedor)
    rota = classifier.classify(t).decision
    if rota.sem_rota:
        pytest.skip("o modelo pediu esclarecimento (comportamento valido): " + (rota.mensagem_modelo or ""))
    res = agentes[rota.areas[0]].run(t, excluir_ids=frozenset({c.id}))   # leave-one-out
    p = res.parecer
    assert c.id not in {e.chunk_id for e in res.recuperados}
    assert p.status_sugerido.is_final and p.conclusao.strip()
    assert all(e.texto and e.fonte for e in p.evidencias)
    assert incoerencias_do_parecer(p.status_sugerido, p.gaps, p.acoes_cliente) == [] or p.status_sugerido.value == "ERRO"
