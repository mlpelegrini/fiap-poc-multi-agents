import pytest

from src.adapters.embedding_openai import OpenAIEmbedding
from src.domain.errors import ConfigurationError


def test_sem_chave_falha_com_mensagem_clara_e_sem_rede(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        OpenAIEmbedding(model="m")


def test_lista_vazia_nao_chama_a_api(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "chave-falsa-so-para-teste")
    assert OpenAIEmbedding(model="m").embed([]) == []


def test_sem_modelo_falha_claro_nao_ha_padrao_escondido():
    with pytest.raises(ConfigurationError, match="modelo"):
        OpenAIEmbedding(model="", api_key="k")


class _Dado:
    def __init__(self, index, embedding):
        self.index, self.embedding = index, embedding


class _ClienteFalso:
    """Substitui o SDK: devolve um vetor [n] por texto 'tn', no formato pedido por `montar`."""

    def __init__(self, montar):
        self.chamadas: list[list[str]] = []
        self.embeddings = self
        self._montar = montar

    def create(self, model, input):
        self.chamadas.append(list(input))
        return type("Resp", (), {"data": self._montar([_Dado(i, [float(t[1:])]) for i, t in enumerate(input)])})()


def _emb(montar, lote=100):
    e = OpenAIEmbedding(model="m", api_key="k", tamanho_lote=lote)
    e._client = _ClienteFalso(montar)
    return e


def _textos(n):
    return [f"t{i}" for i in range(n)]


def test_openai_reordena_pelo_index_quando_vem_fora_de_ordem():
    e = _emb(lambda dados: list(reversed(dados)))
    assert e.embed(_textos(3)) == [[0.0], [1.0], [2.0]]


def test_gemini_sem_index_preserva_a_ordem_de_envio():
    def sem_index(dados):
        for d in dados:
            d.index = None
        return dados
    assert _emb(sem_index).embed(_textos(3)) == [[0.0], [1.0], [2.0]]


def test_divide_em_lotes_e_mantem_a_ordem_global():
    e = _emb(lambda dados: list(reversed(dados)), lote=100)
    assert e.embed(_textos(250)) == [[float(i)] for i in range(250)]
    assert [len(c) for c in e._client.chamadas] == [100, 100, 50]


def test_quantidade_de_vetores_diferente_e_erro_explicito():
    from src.domain.errors import RetrievalError
    with pytest.raises(RetrievalError, match="2 vetores para 3 textos"):
        _emb(lambda dados: dados[:-1]).embed(_textos(3))


def test_gemini_omite_o_index_zero_e_ele_e_deduzido():
    def sem_zero(dados):
        dados[0].index = None
        return list(reversed(dados))
    e = _emb(sem_zero, lote=100)
    assert e.embed(_textos(250)) == [[float(i)] for i in range(250)]


@pytest.mark.parametrize("indices", [[None, None, 2], [0, 0, 1], [0, 1, 7], [None, 1, 1]])
def test_numeracao_ambigua_e_erro_explicito(indices):
    from src.domain.errors import RetrievalError

    def trocar(dados):
        for d, i in zip(dados, indices):
            d.index = i
        return dados
    with pytest.raises(RetrievalError, match="inconsistente"):
        _emb(trocar).embed(_textos(3))
