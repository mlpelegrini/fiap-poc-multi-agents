import pytest

from src.adapters.hybrid_retriever import ChromaHybridRetriever
from src.domain.errors import RetrievalError
from src.domain.models import Chamado
from tests.fakes.embedding import HashEmbedding
from tests.fakes.retriever import InMemoryRetriever


def mk(i, texto, classe, produto="Produto"):
    return Chamado(id=f"R{i}", linha_csv=i + 1, texto=texto, produto=produto, categoria_produto="outros",
                   vendedor="V", tipo_vendedor="vendedor", tipo_cliente="padrao",
                   classe=classe, categoria_informada=classe)


BASE = [
    mk(1, "o pedido atrasou e a entrega nao chegou no prazo", "entrega"),
    mk(2, "o produto chegou com defeito e nao liga", "divergente_defeito"),
    mk(3, "solicito reembolso do valor pago apos a devolucao", "devolucao_ressarcimento"),
    mk(4, "encontrei panfleto de produto proibido na embalagem", "artigo_proibido"),
    mk(5, "a transportadora nao entregou e o rastreio parou", "entrega"),
]


@pytest.fixture(params=["fake", "hibrido"])
def retriever(request):
    r = InMemoryRetriever() if request.param == "fake" else ChromaHybridRetriever(HashEmbedding())
    r.index(BASE)
    return r


def test_resultado_limitado_a_k_com_scores_em_zero_a_um(retriever):
    res = retriever.search("pedido nao entregue atrasou", k=3)
    assert 1 <= len(res) <= 3
    assert all(0 <= e.score <= 1 for e in res)
    assert len({e.chunk_id for e in res}) == len(res)


def test_consulta_identica_a_um_chamado_traz_ele_em_primeiro_com_conteudo_e_fonte(retriever):
    top = retriever.search(BASE[0].texto, k=3)[0]
    assert top.chunk_id == "R1" and top.texto == BASE[0].texto and top.linha_csv == 2
    assert top.fonte == "chamados-200.csv:R1 (linha 2)"


def test_excluir_ids_remove_o_proprio_registro(retriever):
    res = retriever.search(BASE[0].texto, k=5, excluir_ids=frozenset({"R1"}))
    assert res and "R1" not in {e.chunk_id for e in res}


def test_filtro_por_classe(retriever):
    res = retriever.search("pedido", k=5, classes=frozenset({"entrega"}))
    assert res and {e.classe for e in res} == {"entrega"}


def test_filtros_combinados_sem_candidatos_devolvem_lista_vazia(retriever):
    assert retriever.search("pedido", classes=frozenset({"entrega"}),
                            excluir_ids=frozenset({"R1", "R5"})) == []


def test_buscar_sem_indexar_e_erro_explicito():
    for r in (InMemoryRetriever(), ChromaHybridRetriever(HashEmbedding())):
        with pytest.raises(RetrievalError):
            r.search("qualquer")
