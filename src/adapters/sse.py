"""Server-Sent Events: formato do protocolo e gerador assincrono com retomada, filtros e batimento."""
import asyncio
import json
import threading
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


ENCERRANDO = threading.Event()   # acionado quando o servidor recebe Ctrl+C: os fluxos abertos terminam sozinhos
FATIA_ESPERA = 0.5               # a espera longa e fatiada para o fluxo notar o encerramento em ate 0,5 s


async def stream_eventos(eventos: EventosPort, request: Any, atendimento_id: str | None,
                         tipos: Collection[str] | None, ultimo_id: int, espera: float = 15.0) -> AsyncIterator[str]:
    """Entrega o que estiver pendente e depois espera (sem bloquear o loop). Envia `: batimento` a cada `espera`
    segundos sem eventos, para a conexao nao cair. Termina quando o cliente desconecta ou o servidor encerra."""
    atual = ultimo_id
    while not ENCERRANDO.is_set():
        if await request.is_disconnected():
            return
        novos = await asyncio.to_thread(eventos.desde, atual, atendimento_id, tipos)
        if novos:
            for e in novos:
                atual = e.id
                yield formatar_evento(e)
            continue
        restante = espera
        while restante > 0 and not ENCERRANDO.is_set():
            fatia = min(FATIA_ESPERA, restante)
            if await asyncio.to_thread(eventos.aguardar, atual, fatia, atendimento_id, tipos):
                break
            restante -= fatia
        else:
            if not ENCERRANDO.is_set():
                yield ": batimento\n\n"
