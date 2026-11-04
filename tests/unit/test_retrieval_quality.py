"""Recuperacao sobre a base real em leave-one-out: cada chamado e removido do indice de busca
(`excluir_ids`), senao o RAG 'acertaria' encontrando a si mesmo.

Baseline medido (BM25 + embedding de hash de tokens, SEM embeddings reais): top-1 = 0.835,
maioria@5 = 0.78. Limites abaixo sao margens de regressao desse baseline, nao metas.
Com embeddings reais (integracao) espera-se desempenho igual ou melhor, a confirmar.
"""
import collections
from pathlib import Path

import pytest

from src.adapters.csv_source import CsvKnowledgeSource
from src.adapters.hybrid_retriever import ChromaHybridRetriever
from tests.fakes.embedding import HashEmbedding

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"


@pytest.fixture(scope="module")
def avaliacao():
    chamados = CsvKnowledgeSource(CSV).load()
    r = ChromaHybridRetriever(HashEmbedding())
    r.index(chamados)
    top1 = maioria = 0
    for c in chamados:
        ev = r.search(c.texto, k=5, excluir_ids=frozenset({c.id}))
        assert c.id not in {e.chunk_id for e in ev}, "o proprio registro vazou na recuperacao"
        top1 += ev[0].classe == c.classe
        maioria += collections.Counter(e.classe for e in ev).most_common(1)[0][0] == c.classe
    return top1 / len(chamados), maioria / len(chamados)


def test_top1_recupera_a_classe_correta_na_maioria_dos_casos(avaliacao):
    assert avaliacao[0] >= 0.75


def test_maioria_dos_cinco_trechos_concorda_com_a_classe(avaliacao):
    assert avaliacao[1] >= 0.70
