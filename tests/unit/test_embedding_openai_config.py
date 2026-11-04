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
