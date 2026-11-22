"""LLM roteirizado so para testes; NUNCA usado em producao."""
from src.ports.llm import LLMResponse, ToolCall, ToolSpec


def tool_call(name: str, id: str = "call_1", **arguments) -> ToolCall:
    return ToolCall(id=id, name=name, arguments=arguments)


class ScriptedLLM:
    def __init__(self, *responses: LLMResponse):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "tools": tools, "tool_choice": tool_choice})
        if not self._responses:
            raise AssertionError("ScriptedLLM sem respostas restantes")
        return self._responses.pop(0)


class SempreResponde:
    """LLM de teste que devolve sempre a mesma resposta (para provar que a re-tentativa tambem falha)."""

    def __init__(self, resposta: LLMResponse):
        self._resposta = resposta
        self.calls: list[dict] = []

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        self.calls.append({"system": system, "user": user, "tools": tools, "tool_choice": tool_choice})
        return self._resposta
