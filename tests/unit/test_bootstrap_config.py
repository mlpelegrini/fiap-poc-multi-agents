import pytest

from src.bootstrap import Config, carregar_ambiente, resolver_provedor
from src.domain.errors import ConfigurationError

OK = {"LLM_PROVIDER": "openai", "LLM_MODEL": "modelo-x", "EMBEDDING_MODEL": "emb-x", "OPENAI_API_KEY": "chave-openai"}
ANT = {"ANTHROPIC_API_KEY": "chave-anthropic", "VOYAGE_API_KEY": "chave-voyage",
       "ANTHROPIC_LLM_MODEL": "claude-x", "VOYAGE_EMBEDDING_MODEL": "voyage-x"}
OPEN = {"OPENAI_API_KEY": "chave-openai", "OPENAI_LLM_MODEL": "gpt-x", "OPENAI_EMBEDDING_MODEL": "text-x"}


def test_configuracao_minima_valida_usa_padroes_para_o_resto():
    c = Config.from_env(OK)
    assert (c.llm_provider, c.llm_model, c.k) == ("openai", "modelo-x", 5)
    assert c.data_path.name == "chamados-200.csv" and c.trace_dir.name == "traces"
    assert (c.embedding_provider, c.embedding_model) == ("openai", "emb-x")


def test_modelos_nao_tem_padrao_embedding_tambem_e_obrigatorio():
    with pytest.raises(ConfigurationError, match="EMBEDDING_MODEL"):
        Config.from_env({k: v for k, v in OK.items() if k != "EMBEDDING_MODEL"})


def test_modelo_especifico_do_provedor_prevalece_sobre_o_generico():
    c = Config.from_env({**OPEN, "LLM_MODEL": "generico", "EMBEDDING_MODEL": "generico"})
    assert (c.llm_model, c.embedding_model) == ("gpt-x", "text-x")


def test_falta_tudo_e_listada_de_uma_vez_sem_mostrar_valores_de_chave():
    with pytest.raises(ConfigurationError) as e:
        Config.from_env({"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "segredo-anthropic"})
    msg = str(e.value)
    assert "LLM_MODEL" in msg and "VOYAGE_API_KEY" in msg and "EMBEDDING_MODEL" in msg and ".env.example" in msg
    assert "segredo-anthropic" not in msg


def test_anthropic_usa_claude_e_embeddings_da_voyage_e_exige_as_duas_chaves():
    c = Config.from_env(ANT)
    assert (c.llm_provider, c.llm_model, c.embedding_provider, c.embedding_model) == (
        "anthropic", "claude-x", "voyage", "voyage-x")
    sem_voyage = {k: v for k, v in ANT.items() if k != "VOYAGE_API_KEY"}
    with pytest.raises(ConfigurationError, match="VOYAGE_API_KEY"):
        Config.from_env(sem_voyage)
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        Config.from_env({**ANT, "ANTHROPIC_API_KEY": "", "LLM_PROVIDER": "anthropic"})


def test_so_a_chave_da_anthropic_escolhe_anthropic_e_so_a_da_openai_escolhe_openai():
    assert Config.from_env(ANT).llm_provider == "anthropic"
    assert Config.from_env(OPEN).llm_provider == "openai"


def test_as_duas_chaves_sem_escolha_explicita_exigem_selecao_do_provedor():
    with pytest.raises(ConfigurationError, match="LLM_PROVIDER"):
        Config.from_env({**OPEN, **ANT})
    assert Config.from_env({**OPEN, **ANT, "LLM_PROVIDER": "openai"}).llm_model == "gpt-x"
    assert Config.from_env({**OPEN, **ANT, "LLM_PROVIDER": "anthropic"}).llm_model == "claude-x"


# ---------- selecao do provedor ao iniciar ----------
def test_com_as_duas_chaves_pergunta_ao_usuario_e_usa_a_resposta():
    perguntas = []

    def perguntar(opcoes):
        perguntas.append(opcoes)
        return "anthropic"
    env = resolver_provedor({**OPEN, **ANT}, perguntar)
    assert perguntas == [["openai", "anthropic"]] and env["LLM_PROVIDER"] == "anthropic"
    assert Config.from_env(env).llm_provider == "anthropic"


@pytest.mark.parametrize("env", [OPEN, ANT, {**OPEN, **ANT, "LLM_PROVIDER": "openai"}, {}])
def test_nao_pergunta_com_uma_chave_so_nenhuma_ou_escolha_explicita(env):
    def nao_deve_perguntar(opcoes):
        raise AssertionError("perguntou sem necessidade")
    assert resolver_provedor(env, nao_deve_perguntar) == env


def test_resposta_fora_das_opcoes_e_rejeitada():
    with pytest.raises(ConfigurationError, match="provedor"):
        resolver_provedor({**OPEN, **ANT}, lambda opcoes: "gemini")


def test_chaves_em_branco_contam_como_ausentes():
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        Config.from_env({**OK, "OPENAI_API_KEY": "   "})


@pytest.mark.parametrize("env,trecho", [
    ({**OK, "LLM_PROVIDER": "gemini"}, "LLM_PROVIDER"),
    ({**OK, "RETRIEVAL_K": "zero"}, "RETRIEVAL_K"),
    ({**OK, "RETRIEVAL_K": "0"}, "RETRIEVAL_K"),
    ({**OK, "LLM_MAX_TOKENS": "100"}, "LLM_MAX_TOKENS"),
    ({**OK, "LLM_TEMPERATURE": "1.5"}, "LLM_TEMPERATURE"),
])
def test_valores_invalidos_geram_erro_claro(env, trecho):
    with pytest.raises(ConfigurationError, match=trecho):
        Config.from_env(env)


def test_provider_padrao_e_openai_quando_nao_informado():
    env = {k: v for k, v in OK.items() if k != "LLM_PROVIDER"}
    assert Config.from_env(env).llm_provider == "openai"


def test_arquivo_env_e_lido_mas_variaveis_do_ambiente_prevalecem(tmp_path):
    f = tmp_path / ".env"
    f.write_text("LLM_MODEL=do-arquivo\nOPENAI_API_KEY=chave-arquivo\nRETRIEVAL_K=7\n", encoding="utf-8")
    env = carregar_ambiente(f, ambiente={"LLM_MODEL": "do-ambiente"})
    assert env["LLM_MODEL"] == "do-ambiente" and env["RETRIEVAL_K"] == "7"
    assert carregar_ambiente(tmp_path / "nao-existe.env", ambiente={"A": "1"}) == {"A": "1"}


def test_chaves_nao_aparecem_em_repr_str_nem_dump_da_configuracao():
    c = Config.from_env({**OK, "ANTHROPIC_API_KEY": "chave-anthropic-secreta"})
    for texto in (repr(c), str(c), c.model_dump_json(), str(c.model_dump())):
        assert "chave-openai" not in texto and "chave-anthropic-secreta" not in texto
    assert c.openai_api_key.get_secret_value() == "chave-openai"   # mas continua utilizavel


def test_reasoning_effort_da_openai_e_opcional_e_so_vale_para_ela():
    assert Config.from_env(OPEN).openai_reasoning_effort is None
    assert Config.from_env({**OPEN, "OPENAI_REASONING_EFFORT": " none "}).openai_reasoning_effort == "none"


def test_reasoning_effort_chega_ao_adaptador_openai():
    from src.bootstrap import criar_llm
    llm = criar_llm(Config.from_env({**OPEN, "OPENAI_REASONING_EFFORT": "none"}))
    assert llm._reasoning_effort == "none"


def test_limiar_de_recuperacao_fraca_vem_do_dominio_e_pode_ser_recalibrado_por_ambiente():
    from src.domain.policy import LIMIARES
    assert Config.from_env(OK).recuperacao_minima == LIMIARES.recuperacao_minima
    assert Config.from_env({**OK, "RECUPERACAO_MINIMA": "0.4"}).recuperacao_minima == 0.4
    for ruim in ("abc", "1.5", "0"):
        with pytest.raises(ConfigurationError, match="RECUPERACAO_MINIMA"):
            Config.from_env({**OK, "RECUPERACAO_MINIMA": ruim})


def test_decodificacao_vem_do_ambiente_e_tem_padrao_de_sempre():
    padrao = Config.from_env(OK)
    assert padrao.llm_max_tokens == 4096 and padrao.llm_temperature is None
    c = Config.from_env({**OK, "LLM_MAX_TOKENS": "2048", "LLM_TEMPERATURE": "0.2"})
    assert c.llm_max_tokens == 2048 and c.llm_temperature == 0.2
