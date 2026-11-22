import json
import logging
import os
import re
from typing import Any

from openai import OpenAI

from src.domain.errors import ConfigurationError, LLMError
from src.ports.llm import QUALQUER_TOOL, LLMResponse, ToolCall, ToolSpec

log = logging.getLogger(__name__)

# gpt-5.1 em diante (ex.: gpt-5.6-luna) so aceitam function tools no Chat Completions com reasoning_effort="none"; o
# gpt-5 original nao aceita "none", e modelos mais antigos (gpt-4o...) nao aceitam o parametro. Por isso o padrao
# vale so para essa familia; OPENAI_REASONING_EFFORT, quando definido, sempre vence.
_FAMILIA_SO_TOOLS_SEM_RACIOCINIO = re.compile(r"^gpt-5\.\d")
_APRENDIDO: dict[str, str] = {}      # modelo -> esforco aceito, descoberto por erro; vale para o processo todo
_AVISADOS: set[str] = set()


def esforco_padrao(modelo: str | None) -> str | None:
    if not modelo:
        return None
    return _APRENDIDO.get(modelo) or ("none" if _FAMILIA_SO_TOOLS_SEM_RACIOCINIO.match(modelo) else None)


class OpenAILLM:
    """LLMPort sobre OpenAI Chat Completions com function calling real (tool_choice=auto)."""

    def __init__(self, client: Any = None, model: str | None = None, api_key: str | None = None,
                 reasoning_effort: str | None = None):
        self._model = model or os.getenv("LLM_MODEL")
        # configurado vence; senao o padrao da familia do modelo (alguns so aceitam tools com "none")
        self._reasoning_effort = reasoning_effort or esforco_padrao(self._model)
        if not self._model:
            raise ConfigurationError("LLM_MODEL ausente. Defina o modelo no ambiente ou em .env.")
        if client is None:
            key = api_key or os.getenv("OPENAI_API_KEY")
            if not key:
                raise ConfigurationError(
                    "OPENAI_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
            client = OpenAI(api_key=key)
        self._client = client

    def _criar(self, kwargs: dict[str, Any]) -> Any:
        """Chat Completions nao aceita function tools junto de raciocinio em alguns modelos (ex.: gpt-5.6-luna: 400
        "Function tools with reasoning_effort are not supported"). Nesse caso repete UMA vez com reasoning_effort="none"
        e passa a usa-lo nas proximas chamadas, sem exigir configuracao. OPENAI_REASONING_EFFORT continua valendo."""
        try:
            return self._client.chat.completions.create(**kwargs)
        except Exception as e:  # noqa: BLE001
            texto = str(e)
            if not (kwargs.get("tools") and "reasoning_effort" in texto and kwargs.get("reasoning_effort") != "none"):
                raise
            if self._model not in _AVISADOS:            # uma vez por modelo e por processo, nao a cada chamada
                _AVISADOS.add(self._model)
                atual = kwargs.get("reasoning_effort")
                log.warning("o modelo %s nao aceita tools com %s; repetindo com reasoning_effort='none' (defina "
                            "OPENAI_REASONING_EFFORT=none para evitar a chamada extra)", self._model,
                            f"reasoning_effort={atual!r}" if atual else "o raciocinio padrao")
            self._reasoning_effort = "none"
            _APRENDIDO[self._model] = "none"
            return self._client.chat.completions.create(**{**kwargs, "reasoning_effort": "none"})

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
            resp = self._criar(kwargs)
        except Exception as e:  # noqa: BLE001 - qualquer falha do SDK vira erro explicito
            raise LLMError(f"falha na chamada ao OpenAI: {e}") from e
        if getattr(resp.choices[0], "finish_reason", None) == "length":   # resposta cortada no meio
            raise LLMError("resposta do OpenAI cortada pelo limite de tokens")
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError as e:
                raise LLMError(f"argumentos nao-JSON na tool '{tc.function.name}': {e}") from e
            calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        return LLMResponse(text=msg.content, tool_calls=calls, raw=resp.model_dump())
