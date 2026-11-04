"""Contrato de LLMPort: fake e adaptadores reais (estes so rodam com chave; senao, pulados com aviso)."""
import pytest

from src.ports.llm import LLMResponse, ToolSpec
from tests.fakes.llm import ScriptedLLM, tool_call
from tests.real_config import config_real

SOMA = ToolSpec(name="somar", description="Soma dois numeros inteiros a e b e devolve o resultado.",
                parameters={"type": "object",
                            "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}},
                            "required": ["a", "b"]})

INTEGRATION = pytest.mark.integration


@pytest.fixture(params=["fake", pytest.param("openai", marks=INTEGRATION),
                        pytest.param("anthropic", marks=INTEGRATION)])
def llm_for(request):
    """Devolve make(resposta_do_roteiro) -> LLMPort. Nos adaptadores reais o roteiro e ignorado."""
    if request.param == "fake":
        return lambda roteiro: ScriptedLLM(roteiro)
    from src.bootstrap import criar_llm
    real = criar_llm(config_real(request.param))
    return lambda roteiro: real


def test_modelo_chama_a_tool_quando_ela_e_necessaria(llm_for):
    llm = llm_for(LLMResponse(tool_calls=[tool_call("somar", a=2, b=3)], raw={"x": 1}))
    resp = llm.chat("Use as ferramentas quando precisar.", "Quanto e 2 + 3? Use a ferramenta.", [SOMA])
    assert resp.tool_calls and resp.tool_calls[0].name == "somar"
    assert isinstance(resp.tool_calls[0].arguments, dict) and resp.tool_calls[0].id
    assert resp.raw


def test_sem_tools_a_resposta_e_texto(llm_for):
    llm = llm_for(LLMResponse(text="ola"))
    resp = llm.chat("Responda em uma palavra.", "Diga ola.", None)
    assert resp.tool_calls == [] and (resp.text or "").strip()
