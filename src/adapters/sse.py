"""Server-Sent Events: formato do protocolo e gerador assincrono com retomada, filtros e batimento."""
import asyncio
import json
from collections.abc import AsyncIterator, Collection
from typing import Any

from src.ports.eventos import EventoUI, EventosPort


def formatar_evento(e: EventoUI) -> str:
    """JSON em UMA linha (json.dumps escapa quebras): um frame SSE nunca e partido por texto do usuario."""
    return f"id: {e.id}\nevent: {e.tipo}\ndata: {json.dumps(e.dados, ensure_ascii=False)}\n\n"


def parse_last_event_id(valor: str | None) -> int:
    try:
        n = int(valor) if valor is not None else 0
    except ValueError:
        return 0
    return max(n, 0)


async def stream_eventos(eventos: EventosPort, request: Any, atendimento_id: str | None,
                         tipos: Collection[str] | None, ultimo_id: int, espera: float = 15.0) -> AsyncIterator[str]:
    """Entrega o que estiver pendente e depois espera (sem bloquear o loop). Envia `: batimento` a cada `espera`
    segundos sem eventos, para a conexao nao cair. Termina quando o cliente desconecta."""
    atual = ultimo_id
    while True:
        if await request.is_disconnected():
            return
        novos = await asyncio.to_thread(eventos.desde, atual, atendimento_id, tipos)
        if novos:
            for e in novos:
                atual = e.id
                yield formatar_evento(e)
            continue
        if not await asyncio.to_thread(eventos.aguardar, atual, espera, atendimento_id, tipos):
            yield ": batimento\n\n"
