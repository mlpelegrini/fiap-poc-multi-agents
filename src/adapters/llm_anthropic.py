import os
from typing import Any

import anthropic

from src.domain.errors import ConfigurationError, LLMError
from src.ports.llm import QUALQUER_TOOL, LLMResponse, ToolCall, ToolSpec

# restricoes que o modo strict da API recusa (400); o dominio revalida os valores recebidos
_NAO_SUPORTADAS = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                   "minLength", "maxLength", "minItems", "maxItems"}


def _fechar(schema: Any) -> Any:
    """Copia do esquema para o modo strict: additionalProperties=false em todo objeto e sem as restricoes
    numericas/de tamanho que a API nao aceita."""
    if isinstance(schema, dict):
        out = {k: _fechar(v) for k, v in schema.items() if k not in _NAO_SUPORTADAS}
        if out.get("type") == "object":
            out["additionalProperties"] = False
        return out
    if isinstance(schema, list):
        return [_fechar(x) for x in schema]
    return schema


class AnthropicLLM:
    """LLMPort sobre Anthropic Messages com tool use real (tool_choice=auto)."""

    # 1024 cortava a 3a tool paralela do classificador no meio (R00062); a resposta cortada agora e erro explicito
    def __init__(self, client: Any = None, model: str | None = None, max_tokens: int = 4096,
                 api_key: str | None = None, credenciais: Any = None, temperature: float | None = None):
        self._model = model or os.getenv("LLM_MODEL")
        if not self._model:
            raise ConfigurationError("LLM_MODEL ausente. Defina o modelo no ambiente ou em .env.")
        if client is None and credenciais is not None:
            # federacao (WIF): o SDK troca o token OIDC por um token de acesso e renova sozinho antes de expirar
            client = anthropic.Anthropic(credentials=credenciais)
        if client is None:
            key = api_key or os.getenv("ANTHROPIC_API_KEY")
            if not key:
                raise ConfigurationError(
                    "ANTHROPIC_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
            client = anthropic.Anthropic(api_key=key)
        self._client = client
        self._max_tokens = max_tokens
        self._temperature = temperature   # None: não envia (padrão do provedor)

    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self._model, "max_tokens": self._max_tokens, "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        if self._temperature is not None:
            kwargs["temperature"] = self._temperature
        if tools:
            kwargs["tools"] = [{"name": t.name, "description": t.description, "strict": True,
                                "input_schema": _fechar(t.parameters)} for t in tools]
            if tool_choice is None:
                kwargs["tool_choice"] = {"type": "auto"}
            elif tool_choice == QUALQUER_TOOL:
                kwargs["tool_choice"] = {"type": "any"}
            elif tool_choice in {t.name for t in tools}:
                # saida estruturada: exatamente uma chamada (o modelo as vezes emite a mesma tool em paralelo)
                kwargs["tool_choice"] = {"type": "tool", "name": tool_choice, "disable_parallel_tool_use": True}
            else:
                raise LLMError(f"tool_choice '{tool_choice}' para tool nao oferecida")
        try:
            resp = self._client.messages.create(**kwargs)
        except Exception as e:  # noqa: BLE001 - qualquer falha do SDK vira erro explicito
            raise LLMError(f"falha na chamada ao Anthropic: {e}") from e
        if getattr(resp, "stop_reason", None) == "max_tokens":   # tool_use pode ter chegado pela metade
            raise LLMError(f"resposta do Anthropic cortada pelo limite de tokens ({self._max_tokens})")
        textos = [b.text for b in resp.content if b.type == "text"]
        calls = [ToolCall(id=b.id, name=b.name, arguments=dict(b.input))
                 for b in resp.content if b.type == "tool_use"]
        return LLMResponse(text="\n".join(textos) or None, tool_calls=calls, raw=resp.model_dump())
