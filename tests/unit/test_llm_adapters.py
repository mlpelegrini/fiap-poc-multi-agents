"""Adaptadores de LLM sem rede: o cliente do SDK e injetado e simulado SO aqui, em tests/."""
import json
from types import SimpleNamespace as NS

import pytest

from src.adapters.llm_anthropic import AnthropicLLM
from src.adapters.llm_openai import OpenAILLM
from src.domain.errors import ConfigurationError, LLMError
from src.ports.llm import QUALQUER_TOOL, ToolSpec

TOOL = ToolSpec(name="entrega", description="d" * 50,
                parameters={"type": "object", "properties": {"confianca": {"type": "number"}},
                            "required": ["confianca"]})


class Dump(NS):
    def model_dump(self):
        return {"dump": True}


class FakeOpenAIClient:
    def __init__(self, message=None, exc=None):
        self.sent = None
        self._message, self._exc = message, exc
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.sent = kw
        if self._exc:
            raise self._exc
        return Dump(choices=[NS(message=self._message)])


class FakeAnthropicClient:
    def __init__(self, blocks=None, exc=None):
        self.sent = None
        self._blocks, self._exc = blocks, exc
        self.messages = NS(create=self._create)

    def _create(self, **kw):
        self.sent = kw
        if self._exc:
            raise self._exc
        return Dump(content=self._blocks)


# ---------- OpenAI ----------
def test_openai_converte_tools_e_devolve_tool_use_original():
    msg = NS(content=None, tool_calls=[NS(id="c1", function=NS(
        name="entrega", arguments=json.dumps({"confianca": 0.8, "justificativa": "x"})))])
    cli = FakeOpenAIClient(msg)
    resp = OpenAILLM(client=cli, model="m").chat("sys", "usr", [TOOL])
    assert cli.sent["model"] == "m" and cli.sent["tool_choice"] == "auto"
    assert cli.sent["tools"][0] == {"type": "function", "function": {
        "name": "entrega", "description": TOOL.description, "parameters": TOOL.parameters}}
    assert cli.sent["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "usr"}]
    assert [(c.id, c.name, c.arguments["confianca"]) for c in resp.tool_calls] == [("c1", "entrega", 0.8)]
    assert resp.raw == {"dump": True} and resp.text is None


def test_openai_texto_sem_tool_e_sem_tools_no_pedido():
    cli = FakeOpenAIClient(NS(content="Qual produto?", tool_calls=None))
    resp = OpenAILLM(client=cli, model="m").chat("s", "u")
    assert resp.text == "Qual produto?" and resp.tool_calls == []
    assert "tools" not in cli.sent


def test_openai_argumentos_nao_json_sao_erro_explicito():
    msg = NS(content=None, tool_calls=[NS(id="c", function=NS(name="entrega", arguments="{quebrado"))])
    with pytest.raises(LLMError, match="entrega"):
        OpenAILLM(client=FakeOpenAIClient(msg), model="m").chat("s", "u", [TOOL])


def test_openai_falha_do_sdk_vira_llm_error_sem_esconder_a_causa():
    with pytest.raises(LLMError, match="timeout"):
        OpenAILLM(client=FakeOpenAIClient(exc=RuntimeError("timeout")), model="m").chat("s", "u")


def test_openai_sem_chave_ou_modelo_falha_com_mensagem_clara(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("LLM_MODEL", "m")
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        OpenAILLM()
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.delenv("LLM_MODEL")
    with pytest.raises(ConfigurationError, match="LLM_MODEL"):
        OpenAILLM()


# ---------- Anthropic ----------
def test_anthropic_converte_tools_e_devolve_tool_use_original():
    blocks = [NS(type="text", text="vou rotear"),
              NS(type="tool_use", id="tu1", name="entrega", input={"confianca": 0.9, "justificativa": "x"})]
    cli = FakeAnthropicClient(blocks)
    resp = AnthropicLLM(client=cli, model="m").chat("sys", "usr", [TOOL])
    assert cli.sent["system"] == "sys" and cli.sent["tool_choice"] == {"type": "auto"}
    enviado = cli.sent["tools"][0]
    assert (enviado["name"], enviado["description"]) == ("entrega", TOOL.description)
    assert enviado["strict"] is True                                     # a saida tem de seguir o esquema
    assert enviado["input_schema"] == {**TOOL.parameters, "additionalProperties": False}
    assert "additionalProperties" not in TOOL.parameters                 # o ToolSpec original nao e alterado
    assert cli.sent["messages"] == [{"role": "user", "content": "usr"}]
    assert [(c.id, c.name, c.arguments["confianca"]) for c in resp.tool_calls] == [("tu1", "entrega", 0.9)]
    assert resp.text == "vou rotear" and resp.raw == {"dump": True}


def test_anthropic_decodificacao_so_envia_temperature_quando_configurada():
    cli = FakeAnthropicClient([NS(type="text", text="ok")])
    AnthropicLLM(client=cli, model="m").chat("s", "u")
    assert cli.sent["max_tokens"] == 4096 and "temperature" not in cli.sent   # padrao do provedor
    AnthropicLLM(client=cli, model="m", max_tokens=2048, temperature=0.2).chat("s", "u")
    assert cli.sent["max_tokens"] == 2048 and cli.sent["temperature"] == 0.2


def test_anthropic_falha_do_sdk_vira_llm_error():
    with pytest.raises(LLMError, match="limite"):
        AnthropicLLM(client=FakeAnthropicClient(exc=RuntimeError("limite")), model="m").chat("s", "u")


def test_anthropic_sem_chave_ou_modelo_falha_com_mensagem_clara(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LLM_MODEL", "m")
    with pytest.raises(ConfigurationError, match="ANTHROPIC_API_KEY"):
        AnthropicLLM()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.delenv("LLM_MODEL")
    with pytest.raises(ConfigurationError, match="LLM_MODEL"):
        AnthropicLLM()


# ---------- tool_choice forcado (saida estruturada dos subagentes) ----------
def test_openai_forca_uma_tool_especifica():
    cli = FakeOpenAIClient(NS(content=None, tool_calls=[NS(id="c", function=NS(name="entrega", arguments="{}"))]))
    OpenAILLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice="entrega")
    assert cli.sent["tool_choice"] == {"type": "function", "function": {"name": "entrega"}}
    assert cli.sent["parallel_tool_calls"] is False   # saida estruturada: uma unica chamada


def test_anthropic_forca_uma_tool_especifica():
    cli = FakeAnthropicClient([NS(type="tool_use", id="t", name="entrega", input={})])
    AnthropicLLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice="entrega")
    assert cli.sent["tool_choice"] == {"type": "tool", "name": "entrega", "disable_parallel_tool_use": True}


def test_tool_choice_para_tool_que_nao_foi_oferecida_e_erro():
    with pytest.raises(LLMError, match="nao oferecida"):
        OpenAILLM(client=FakeOpenAIClient(NS(content="x", tool_calls=None)), model="m").chat(
            "s", "u", [TOOL], tool_choice="outra")
    with pytest.raises(LLMError, match="nao oferecida"):
        AnthropicLLM(client=FakeAnthropicClient([]), model="m").chat("s", "u", [TOOL], tool_choice="outra")


def test_chave_pode_ser_passada_explicitamente_sem_depender_do_ambiente(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert OpenAILLM(model="m", api_key="k-explicita")
    assert AnthropicLLM(model="m", api_key="k-explicita")


def test_openai_envia_reasoning_effort_so_quando_configurado():
    msg = NS(content="ok", tool_calls=None)
    sem = FakeOpenAIClient(msg)
    OpenAILLM(client=sem, model="m").chat("s", "u", None)
    assert "reasoning_effort" not in sem.sent                      # sem configuracao, nada e enviado
    com = FakeOpenAIClient(msg)
    OpenAILLM(client=com, model="m", reasoning_effort="none").chat("s", "u", [TOOL])
    assert com.sent["reasoning_effort"] == "none"


@pytest.fixture
def sem_memoria_de_esforco():
    from src.adapters import llm_openai
    llm_openai._APRENDIDO.clear(); llm_openai._AVISADOS.clear()  # noqa: E702
    yield
    llm_openai._APRENDIDO.clear(); llm_openai._AVISADOS.clear()  # noqa: E702


class OpenAIQueRejeitaTools(FakeOpenAIClient):
    """Simula modelos como gpt-5.6-luna: 400 se vier tools sem reasoning_effort='none'."""
    def __init__(self, message):
        super().__init__(message)
        self.chamadas = []
        self.chat = NS(completions=NS(create=self._tentar))

    def _tentar(self, **kw):
        self.chamadas.append(kw)
        if kw.get("tools") and kw.get("reasoning_effort") != "none":
            raise RuntimeError("Error code: 400 - Function tools with reasoning_effort are not supported for gpt-5.6-luna "
                               "in /v1/chat/completions. To use function tools, use /v1/responses or set reasoning_effort to 'none'.")  # noqa: E501
        return self._create(**kw)


def test_openai_repete_com_reasoning_effort_none_quando_o_modelo_rejeita_tools_e_lembra(sem_memoria_de_esforco):
    cli = OpenAIQueRejeitaTools(NS(content="ok", tool_calls=None))
    llm = OpenAILLM(client=cli, model="modelo-novo")             # fora da familia conhecida e sem OPENAI_REASONING_EFFORT
    assert llm.chat("s", "u", [TOOL]).text == "ok"
    assert len(cli.chamadas) == 2 and "reasoning_effort" not in cli.chamadas[0] and cli.chamadas[1]["reasoning_effort"] == "none"
    llm.chat("s", "u", [TOOL])
    assert len(cli.chamadas) == 3 and cli.chamadas[2]["reasoning_effort"] == "none"      # lembrou: sem nova tentativa


def test_familia_gpt_5_ponto_n_ja_nasce_com_none_e_nao_gasta_chamada_extra_nem_loga(sem_memoria_de_esforco, caplog):
    cli = OpenAIQueRejeitaTools(NS(content="ok", tool_calls=None))
    with caplog.at_level("WARNING"):
        OpenAILLM(client=cli, model="gpt-5.6-luna").chat("s", "u", [TOOL])
    assert len(cli.chamadas) == 1 and cli.chamadas[0]["reasoning_effort"] == "none"
    assert not caplog.records


def test_modelos_fora_da_familia_nao_recebem_reasoning_effort_por_padrao(sem_memoria_de_esforco):
    for modelo in ("gpt-4o", "gpt-4.1-mini", "gpt-5", "gpt-5-mini", "m"):
        cli = FakeOpenAIClient(NS(content="ok", tool_calls=None))
        OpenAILLM(client=cli, model=modelo).chat("s", "u", [TOOL])
        assert "reasoning_effort" not in cli.sent, modelo


def test_valor_configurado_vence_o_padrao_da_familia(sem_memoria_de_esforco):
    cli = FakeOpenAIClient(NS(content="ok", tool_calls=None))
    OpenAILLM(client=cli, model="gpt-5.6-luna", reasoning_effort="low").chat("s", "u", None)     # sem tools: sem conflito
    assert cli.sent["reasoning_effort"] == "low"


def test_aviso_de_repeticao_sai_uma_vez_por_modelo_e_o_aprendizado_vale_para_novas_instancias(sem_memoria_de_esforco, caplog):
    msg = NS(content="ok", tool_calls=None)
    with caplog.at_level("WARNING"):
        a = OpenAIQueRejeitaTools(msg)
        OpenAILLM(client=a, model="modelo-novo").chat("s", "u", [TOOL])
        b = OpenAIQueRejeitaTools(msg)
        OpenAILLM(client=b, model="modelo-novo").chat("s", "u", [TOOL])                         # outra instancia, mesmo processo
    assert len(a.chamadas) == 2 and len(b.chamadas) == 1                                          # b ja nasce sabendo
    avisos = [r.getMessage() for r in caplog.records]
    assert len(avisos) == 1 and "reasoning_effort=None" not in avisos[0] and "modelo-novo" in avisos[0]


def test_openai_nao_repete_outros_erros_nem_erros_que_nao_sao_de_reasoning_effort():
    cli = FakeOpenAIClient(exc=RuntimeError("Error code: 429 - limite de requisicoes"))
    with pytest.raises(LLMError, match="429"):
        OpenAILLM(client=cli, model="m").chat("s", "u", [TOOL])
    com_none = OpenAIQueRejeitaTools(NS(content="x", tool_calls=None))
    com_none._create = lambda **kw: (_ for _ in ()).throw(RuntimeError("reasoning_effort invalido"))   # falha ja com "none"
    with pytest.raises(LLMError, match="reasoning_effort invalido"):
        OpenAILLM(client=com_none, model="m", reasoning_effort="none").chat("s", "u", [TOOL])
    assert len(com_none.chamadas) == 1                                                                 # nao entra em loop


def test_anthropic_strict_fecha_objetos_aninhados():
    aninhada = ToolSpec(name="t", description="d" * 50, parameters={"type": "object", "properties": {
        "itens": {"type": "array", "items": {"type": "object", "properties": {"a": {"type": "string"}}}}}})
    cli = FakeAnthropicClient([NS(type="text", text="x")])
    AnthropicLLM(client=cli, model="m").chat("s", "u", [aninhada])
    itens = cli.sent["tools"][0]["input_schema"]["properties"]["itens"]["items"]
    assert itens["additionalProperties"] is False


def test_anthropic_strict_remove_restricoes_que_a_api_nao_suporta_mantendo_o_resto():
    # a API recusa minimum/maximum em number no modo strict; a faixa e revalidada pelo dominio
    com_faixa = ToolSpec(name="t", description="d" * 50, parameters={"type": "object", "properties": {
        "c": {"type": "number", "minimum": 0, "maximum": 1, "description": "confianca de 0 a 1"},
        "s": {"type": "string", "minLength": 1, "maxLength": 9}}, "required": ["c"]})
    cli = FakeAnthropicClient([NS(type="text", text="x")])
    AnthropicLLM(client=cli, model="m").chat("s", "u", [com_faixa])
    props = cli.sent["tools"][0]["input_schema"]["properties"]
    assert props["c"] == {"type": "number", "description": "confianca de 0 a 1"}
    assert props["s"] == {"type": "string"}
    assert "minimum" in com_faixa.parameters["properties"]["c"]            # original intacto


# ---------- QUALQUER_TOOL: o modelo precisa chamar alguma das tools oferecidas (fase 2) ----------
def test_openai_exige_alguma_tool_com_required():
    from src.ports.llm import QUALQUER_TOOL
    cli = FakeOpenAIClient(NS(content=None, tool_calls=[NS(id="c", function=NS(name="entrega", arguments="{}"))]))
    OpenAILLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice=QUALQUER_TOOL)
    assert cli.sent["tool_choice"] == "required"


def test_anthropic_exige_alguma_tool_com_any():
    from src.ports.llm import QUALQUER_TOOL
    cli = FakeAnthropicClient([NS(type="tool_use", id="t", name="entrega", input={})])
    AnthropicLLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice=QUALQUER_TOOL)
    assert cli.sent["tool_choice"] == {"type": "any"}


def test_tools_paralelas_continuam_permitidas_quando_o_modelo_escolhe_livremente():
    """Classificador (multiarea) e Agente de Atendimento nao forcam uma tool: nao se desliga o paralelismo."""
    cli = FakeOpenAIClient(NS(content=None, tool_calls=[]))
    OpenAILLM(client=cli, model="m").chat("s", "u", [TOOL])
    OpenAILLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice=QUALQUER_TOOL)
    assert "parallel_tool_calls" not in cli.sent
    cli = FakeAnthropicClient([])
    AnthropicLLM(client=cli, model="m").chat("s", "u", [TOOL])
    assert cli.sent["tool_choice"] == {"type": "auto"}
    AnthropicLLM(client=cli, model="m").chat("s", "u", [TOOL], tool_choice=QUALQUER_TOOL)
    assert cli.sent["tool_choice"] == {"type": "any"}


# ---------- resposta cortada pelo limite de tokens: erro explicito com a causa certa ----------
class FakeAnthropicCortado(FakeAnthropicClient):
    def _create(self, **kw):
        self.sent = kw
        return Dump(content=self._blocks, stop_reason="max_tokens")


def test_anthropic_resposta_cortada_pelo_limite_e_erro_explicito_e_nao_tool_use_incompleto():
    # caso real (R00062): a 3a tool paralela do classificador chegou so com 'confianca' (cortada no meio)
    cortada = [NS(type="tool_use", id="t1", name="entrega", input={"confianca": 0.6})]
    with pytest.raises(LLMError, match="limite de tokens"):
        AnthropicLLM(client=FakeAnthropicCortado(cortada), model="m").chat("s", "u", [TOOL])


def test_anthropic_tem_folga_de_tokens_para_varias_tools_paralelas():
    cli = FakeAnthropicClient([NS(type="text", text="ok")])
    AnthropicLLM(client=cli, model="m").chat("s", "u")
    assert cli.sent["max_tokens"] >= 4096


def test_openai_resposta_cortada_pelo_limite_e_erro_explicito():
    class Cortado(FakeOpenAIClient):
        def _create(self, **kw):
            self.sent = kw
            return Dump(choices=[NS(message=self._message, finish_reason="length")])
    msg = NS(content="texto pela metade", tool_calls=None)
    with pytest.raises(LLMError, match="limite de tokens"):
        OpenAILLM(client=Cortado(msg), model="m").chat("s", "u")
