import json
import os
from typing import Any

from openai import OpenAI

from src.domain.errors import ConfigurationError, LLMError
from src.ports.llm import QUALQUER_TOOL, LLMResponse, ToolCall, ToolSpec


class OpenAILLM:
    """LLMPort sobre OpenAI Chat Completions com function calling real (tool_choice=auto)."""

    def __init__(self, client: Any = None, model: str | None = None, api_key: str | None = None,
                 reasoning_effort: str | None = None):
        self._reasoning_effort = reasoning_effort or None   # alguns modelos so aceitam tools com "none"
        self._model = model or os.getenv("LLM_MODEL")
        if not self._model:
            raise ConfigurationError("LLM_MODEL ausente. Defina o modelo no ambiente ou em .env.")
        if client is None:
            key = api_key or os.getenv("OPENAI_API_KEY")
            if not key:
                raise ConfigurationError(
                    "OPENAI_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
            client = OpenAI(api_key=key)
        self._client = client

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if self._reasoning_effort:
            kwargs["reasoning_effort"] = self._reasoning_effort
        if tools:
            kwargs["tools"] = [{"type": "function", "function": {
                "name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]
            if tool_choice is None:
                kwargs["tool_choice"] = "auto"
            elif tool_choice == QUALQUER_TOOL:
                kwargs["tool_choice"] = "required"
            elif tool_choice in {t.name for t in tools}:
                kwargs["tool_choice"] = {"type": "function", "function": {"name": tool_choice}}
                kwargs["parallel_tool_calls"] = False   # saida estruturada: exatamente uma chamada
            else:
                raise LLMError(f"tool_choice '{tool_choice}' para tool nao oferecida")
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - qualquer falha do SDK vira erro explicito
            raise LLMError(f"falha na chamada ao OpenAI: {e}") from e
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError as e:
                raise LLMError(f"argumentos nao-JSON na tool '{tc.function.name}': {e}") from e
            calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        return LLMResponse(text=msg.content, tool_calls=calls, raw=resp.model_dump())
