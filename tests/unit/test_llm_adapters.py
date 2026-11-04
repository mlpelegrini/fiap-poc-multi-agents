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
