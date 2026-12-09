"""LLM roteirizado so para testes; NUNCA usado em producao."""
from collections.abc import Callable

from src.ports.llm import LLMResponse, ToolCall, ToolSpec

# Uma resposta roteirizada pode depender das tools oferecidas (ex.: o compositor so aceita avisos
# sobre as lacunas que a tool lista); nesse caso o roteiro traz uma funcao tools -> LLMResponse.
Roteiro = LLMResponse | Callable[[list[ToolSpec] | None], LLMResponse]


def tool_call(name: str, id: str = "call_1", **arguments) -> ToolCall:
    return ToolCall(id=id, name=name, arguments=arguments)


class ScriptedLLM:
    def __init__(self, *responses: Roteiro):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "tools": tools, "tool_choice": tool_choice})
        if not self._responses:
            raise AssertionError("ScriptedLLM sem respostas restantes")
        r = self._responses.pop(0)
        return r(tools) if callable(r) else r


class SempreResponde:
    """LLM de teste que devolve sempre a mesma resposta (para provar que a re-tentativa tambem falha)."""

    def __init__(self, resposta: Roteiro):
        self._resposta = resposta
        self.calls: list[dict] = []

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "tools": tools, "tool_choice": tool_choice})
        return self._resposta(tools) if callable(self._resposta) else self._resposta


def responde_cliente(textos=("Aviso de teste.",), raw=None, **args) -> Roteiro:
    """Compositor bem-comportado: um aviso por lacuna que a tool `responder_cliente` oferece (textos em ciclo).
    Sem textos, nao manda aviso nenhum (para provar que a validacao exige os avisos)."""
    textos = list(textos)

    def responder(tools):
        props = tools[0].parameters["properties"]
        if "avisos" not in props:          # caso sem lacunas: a tool nem oferece o campo
            return LLMResponse(tool_calls=[tool_call("responder_cliente", **args)], raw=raw or {})
        tipos = props["avisos"]["items"]["properties"]["lacuna"]["enum"] if textos else []
        avisos = [{"lacuna": t, "texto": textos[i % len(textos)]} for i, t in enumerate(tipos)]
        return LLMResponse(tool_calls=[tool_call("responder_cliente", avisos=avisos, **args)], raw=raw or {})
    return responder
