import pytest

from tests.fakes.embedding import HashEmbedding
from tests.real_config import config_real


@pytest.fixture(params=["fake", "openai", "voyage"])
def emb(request):
    if request.param == "fake":
        return HashEmbedding()
    from src.bootstrap import criar_embedding
    return criar_embedding(config_real("openai" if request.param == "openai" else "anthropic"))


def test_um_vetor_por_texto_com_mesma_dimensao(emb):
    vs = emb.embed(["meu pedido atrasou", "produto com defeito", "reembolso"])
    assert len(vs) == 3 and len({len(v) for v in vs}) == 1 and len(vs[0]) > 0


def test_textos_iguais_geram_vetores_proximos(emb):
    a, b = emb.embed(["pedido atrasado", "pedido atrasado"])
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = sum(x * x for x in a) ** .5, sum(y * y for y in b) ** .5
    assert dot / (na * nb) > 0.99


def test_lista_vazia_devolve_lista_vazia(emb):
    assert emb.embed([]) == []
