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
