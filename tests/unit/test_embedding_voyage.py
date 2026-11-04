import json

import httpx
import pytest

from src.adapters.embedding_voyage import VoyageEmbedding
from src.domain.errors import ConfigurationError, RetrievalError


def cliente(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def resposta_ok(request):
    corpo = json.loads(request.content)
    # devolve fora de ordem para provar que o adaptador reordena por index
    data = [{"index": i, "embedding": [float(i), 1.0]} for i in range(len(corpo["input"]))]
    return httpx.Response(200, json={"data": list(reversed(data))})


def test_sem_chave_ou_sem_modelo_falha_claro_e_sem_rede():
    with pytest.raises(ConfigurationError, match="VOYAGE_API_KEY"):
        VoyageEmbedding(model="m", api_key="")
    with pytest.raises(ConfigurationError, match="modelo"):
        VoyageEmbedding(model="", api_key="k")


def test_envia_modelo_textos_e_chave_no_cabecalho_e_reordena_por_index():
    vistos = []

    def h(request):
        vistos.append(request)
        return resposta_ok(request)
    emb = VoyageEmbedding(model="voyage-x", api_key="segredo", client=cliente(h))
    assert emb.embed(["a", "b", "c"]) == [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0]]
    req = vistos[0]
    assert req.headers["authorization"] == "Bearer segredo" and str(req.url).endswith("/v1/embeddings")
    assert json.loads(req.content) == {"model": "voyage-x", "input": ["a", "b", "c"]}


def test_lista_vazia_nao_chama_a_api():
    def h(request):
        raise AssertionError("chamou a API")
    assert VoyageEmbedding(model="m", api_key="k", client=cliente(h)).embed([]) == []


def test_textos_em_lotes_respeitando_o_limite_e_mantendo_a_ordem():
    tamanhos = []

    def h(request):
        tamanhos.append(len(json.loads(request.content)["input"]))
        return resposta_ok(request)
    emb = VoyageEmbedding(model="m", api_key="k", client=cliente(h), tamanho_lote=3)
    assert len(emb.embed([str(i) for i in range(7)])) == 7 and tamanhos == [3, 3, 1]


def test_erro_http_vira_retrieval_error_sem_vazar_a_chave():
    def h(request):
        return httpx.Response(401, json={"detail": "Provided API key is invalid."})
    with pytest.raises(RetrievalError) as e:
        VoyageEmbedding(model="m", api_key="segredo-xyz", client=cliente(h)).embed(["a"])
    assert "401" in str(e.value) and "segredo-xyz" not in str(e.value)


def test_resposta_com_quantidade_errada_e_erro_explicito():
    def h(request):
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]})
    with pytest.raises(RetrievalError, match="2"):
        VoyageEmbedding(model="m", api_key="k", client=cliente(h)).embed(["a", "b"])
