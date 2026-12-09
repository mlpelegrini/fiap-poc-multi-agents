"""Contrato `atender(texto, categoria)` do template da disciplina (Aula 6), como adaptador de entrada.

Fachada fina sobre o TicketHandlerPort (o ProcessTicket da fase 1): monta o chamado, chama o fluxo completo
(classificador -> subagentes com RAG -> compositor) e devolve o dicionario do contrato. Sem logica de negocio:
status, areas e resposta sao os do fluxo, inclusive ERRO explicito. Usada por agente/atender.py (gate, smoke, CLI)
e pela rota /api/atender (front/app.py).

E uma ANALISE do chamado, nao um atendimento: nada e entregue a um cliente nem gravado como atendimento, entao o
HITL da web (/help + /operador) segue como o unico caminho de resposta a cliente.
"""
import uuid
from collections.abc import Mapping
from typing import Any

from src.domain.area import CLASSES_DA_BASE, Area
from src.domain.models import Ticket
from src.ports.ticket_handler import TicketHandlerPort

MAX_TEXTO = 4000            # mesmo teto do texto do operador: limita custo de LLM por chamada
SEM_ROTA = "outros"


def categoria_das_areas(areas: list[str]) -> str:
    """Classe da base correspondente a primeira area acionada; sem area (sem rota ou erro), `outros`."""
    if not areas:
        return SEM_ROTA
    return next(iter(sorted(CLASSES_DA_BASE[Area(areas[0])])))


def atender(handler: TicketHandlerPort, texto: str, categoria: str | None,
            versoes: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("texto do chamado vazio")
    if len(texto) > MAX_TEXTO:
        raise ValueError(f"texto do chamado passa de {MAX_TEXTO} caracteres")
    ticket = Ticket(id=f"API-{uuid.uuid4().hex[:12]}", texto=texto.strip(), categoria_informada=categoria or None)
    r = handler.handle(ticket)
    return {
        "resposta": r.resposta.mensagem,
        "categoria": categoria_das_areas(r.areas),
        "status": r.status.value,
        "areas": list(r.areas),
        "proximos_passos": list(r.resposta.proximos_passos),
        "avisos": list(r.resposta.avisos),
        "fontes": list(r.resposta.fontes),
        "categoria_informada": ticket.categoria_informada,
        "chamado_id": ticket.id,
        "execucao": r.execucao,              # liga a resposta ao trace
        "versoes": dict(versoes),
    }
