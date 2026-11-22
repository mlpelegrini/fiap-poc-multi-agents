"""Composicao: base CSV real + retriever hibrido real + trace JSONL real; so LLM e embeddings sao dubles."""
import pytest

from src.bootstrap import Config, criar_sistema, montar
from src.domain.errors import ConfigurationError
from src.domain.models import Ticket
from src.domain.status import TicketStatus as S
from src.ports.llm import LLMResponse
from tests.fakes.embedding import HashEmbedding
from tests.fakes.llm import ScriptedLLM, tool_call


def config(tmp_path):
    return Config.from_env({"LLM_MODEL": "m", "EMBEDDING_MODEL": "e", "OPENAI_API_KEY": "k", "TRACE_DIR": str(tmp_path / "traces")})


def roteiro():
    return ScriptedLLM(
        LLMResponse(tool_calls=[tool_call("artigo_proibido", confianca=0.9, justificativa="j")]),
        LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="Precisamos de dados.",
                                          status_sugerido="AGUARDANDO_CLIENTE", fontes_citadas=[],
                                          acoes_cliente=["Envie o link do anuncio"], dados_faltantes=[])]),
        LLMResponse(tool_calls=[tool_call("responder_cliente", mensagem="Precisamos de mais dados.",
                                          proximos_passos=["Envie o link do anuncio"],
                                          avisos=["a", "b", "c", "d", "e", "f"])]))


def test_montar_indexa_os_200_chamados_da_base_original(tmp_path):
    s = montar(config(tmp_path), roteiro(), HashEmbedding())
    assert len(s.chamados) == 200


def test_chamado_percorre_o_sistema_montado_e_deixa_trace_em_disco(tmp_path):
    s = montar(config(tmp_path), roteiro(), HashEmbedding())
    c = s.chamados[0]
    res = s.handler.handle(Ticket(id=c.id, texto=c.texto, produto=c.produto), excluir_ids=frozenset({c.id}))
    assert res.status is S.AGUARDANDO_CLIENTE and res.areas == ["artigo_proibido"]
    eventos = s.trace.read(c.id)
    assert eventos[-1].etapa == "status_final" and eventos[-1].execucao == res.execucao
    assert (tmp_path / "traces" / f"{c.id}.jsonl").is_file()
    chunks = [ch for e in eventos if e.etapa == "subagente" for ch in e.chunks]
    assert chunks and c.id not in {ch.id for ch in chunks}      # leave-one-out chegou ao RAG


def test_criar_sistema_sem_chave_falha_cedo_com_mensagem_clara(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        criar_sistema(Config(llm_provider="openai", llm_model="m", embedding_model="e", trace_dir=tmp_path))


def test_criar_embedding_escolhe_o_adaptador_pelo_provedor():
    from src.adapters.embedding_openai import OpenAIEmbedding
    from src.adapters.embedding_voyage import VoyageEmbedding
    from src.bootstrap import criar_embedding
    ant = Config.from_env({"ANTHROPIC_API_KEY": "a", "VOYAGE_API_KEY": "v", "ANTHROPIC_LLM_MODEL": "c",
                           "VOYAGE_EMBEDDING_MODEL": "ve"})
    ope = Config.from_env({"OPENAI_API_KEY": "o", "LLM_MODEL": "g", "EMBEDDING_MODEL": "te"})
    assert isinstance(criar_embedding(ant), VoyageEmbedding)
    assert isinstance(criar_embedding(ope), OpenAIEmbedding)


def test_criar_llm_escolhe_o_adaptador_pelo_provedor():
    from src.adapters.llm_anthropic import AnthropicLLM
    from src.adapters.llm_openai import OpenAILLM
    from src.bootstrap import criar_llm
    ant = Config.from_env({"ANTHROPIC_API_KEY": "a", "VOYAGE_API_KEY": "v", "ANTHROPIC_LLM_MODEL": "c",
                           "VOYAGE_EMBEDDING_MODEL": "ve"})
    ope = Config.from_env({"OPENAI_API_KEY": "o", "LLM_MODEL": "g", "EMBEDDING_MODEL": "te"})
    assert isinstance(criar_llm(ant), AnthropicLLM) and isinstance(criar_llm(ope), OpenAILLM)


# ---------- interface web ----------
def _env_web(tmp_path, **extra):
    return {"OPENAI_API_KEY": "o", "OPENAI_LLM_MODEL": "g", "OPENAI_EMBEDDING_MODEL": "te",
            "ANTHROPIC_API_KEY": "a", "ANTHROPIC_LLM_MODEL": "c", "TRACE_DIR": str(tmp_path / "t"), **extra}


def test_montar_web_oferece_so_provedores_configurados_e_explica_os_indisponiveis(tmp_path):
    from fastapi.testclient import TestClient

    from src.bootstrap import montar_web
    app = montar_web(_env_web(tmp_path))          # anthropic sem VOYAGE_API_KEY/modelo de embeddings
    cfg = TestClient(app, base_url="http://localhost").get("/api/config").json()
    assert cfg["provedores"] == ["openai"] and "VOYAGE_API_KEY" in cfg["indisponiveis"]["anthropic"]
    assert len(cfg["chamados"]) == 200


def test_montar_web_com_os_dois_provedores_validos_lista_os_dois(tmp_path):
    from fastapi.testclient import TestClient

    from src.bootstrap import montar_web
    env = _env_web(tmp_path, VOYAGE_API_KEY="v", VOYAGE_EMBEDDING_MODEL="ve")
    cfg = TestClient(montar_web(env), base_url="http://localhost").get("/api/config").json()
    assert cfg["provedores"] == ["openai", "anthropic"] and cfg["indisponiveis"] == {}


def test_montar_web_respeita_llm_provider_explicito(tmp_path):
    from fastapi.testclient import TestClient

    from src.bootstrap import montar_web
    env = _env_web(tmp_path, LLM_PROVIDER="openai", VOYAGE_API_KEY="v", VOYAGE_EMBEDDING_MODEL="ve")
    cfg = TestClient(montar_web(env), base_url="http://localhost").get("/api/config").json()
    assert cfg["provedores"] == ["openai"]


def test_montar_web_sem_nenhum_provedor_valido_falha_listando_o_que_falta(tmp_path):
    from src.bootstrap import montar_web
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        montar_web({"TRACE_DIR": str(tmp_path / "t")})



def test_montar_carrega_a_politica_das_cinco_areas_e_entrega_aos_subagentes(tmp_path):
    from src.domain.area import Area
    s = montar(config(tmp_path), roteiro(), HashEmbedding())
    assert set(s.politicas) == set(Area) and all(s.politicas[a] for a in Area)


def test_montar_entrega_aos_subagentes_o_limiar_configurado(tmp_path):
    from src.domain.area import Area
    c = config(tmp_path).model_copy(update={"recuperacao_minima": 0.42})
    s = montar(c, roteiro(), HashEmbedding())
    assert all(s.handler._agents[a]._limiares.recuperacao_minima == 0.42 for a in Area)
