"""Porta do LLM com function calling. Tipos neutros de provedor."""
from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict, Field


# `tool_choice=QUALQUER_TOOL`: o modelo escolhe, mas PRECISA chamar alguma das tools oferecidas.
QUALQUER_TOOL = "__qualquer_tool__"


class ToolSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema (type=object)


class ToolCall(BaseModel):
    """tool_use devolvido pelo modelo, sem interpretacao."""
    model_config = ConfigDict(frozen=True)
    id: str
    name: str
    arguments: dict[str, Any]


class LLMResponse(BaseModel):
    text: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)  # resposta original do provedor, para o trace


class LLMPort(Protocol):
    def chat(self, system: str, user: str, tools: list[ToolSpec] | None = None,
             tool_choice: str | None = None) -> LLMResponse:
        """Uma volta de chat. Por padrao o modelo decide livremente chamar zero, uma ou varias tools;
        `tool_choice=<nome>` forca a chamada daquela tool (saida estruturada)."""
        ...
