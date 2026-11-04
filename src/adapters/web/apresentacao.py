"""Apresentacao para o CLIENTE: rotulos em pt-BR e visoes de mensagem. Lista BRANCA do que pode chegar a tela:
trace, chunks, scores, nomes de agentes, motivos de pausa e `meta` interno nunca passam por aqui."""
from datetime import datetime
from typing import Any

from src.domain.atendimento import Autor, Mensagem, StatusAtendimento, StatusPedido

ATALHOS: dict[str, tuple[str, str]] = {
    "onde-esta-meu-pedido": ("Onde está meu pedido?", "Quero saber onde está o meu pedido."),
    "devolucao-e-reembolso": ("Devolução e reembolso", "Quero devolver este pedido e receber o reembolso."),
    "produto-com-defeito": ("Produto com defeito", "O produto chegou com defeito."),
    "recebi-algo-diferente": ("Recebi algo diferente do que comprei", "Recebi um produto diferente do que comprei."),
    "item-permitido": ("Dúvida sobre item permitido", "Tenho uma dúvida sobre se este item é permitido na plataforma."),
}

STATUS_PEDIDO = {StatusPedido.ENTREGUE: "Entregue", StatusPedido.AGUARDANDO_ENTREGA: "Aguardando entrega"}

STATUS_ATENDIMENTO = {
    StatusAtendimento.ABERTO: "Aberto",
    StatusAtendimento.EM_PROCESSAMENTO: "Analisando sua mensagem",
    StatusAtendimento.AGUARDANDO_OPERADOR: "Em análise por um atendente humano",
    StatusAtendimento.RESPONDIDO: "Respondido",
    StatusAtendimento.ENCERRADO: "Encerrado",
}

AUTOR = {Autor.CLIENTE: "Você", Autor.ATENDIMENTO: "Atendimento virtual Quantum", Autor.OPERADOR: "Atendente humano"}

DESFECHO = {"SOLUCAO": "Solução", "INSTRUCOES": "O que precisamos de você",
            "IMPOSSIBILIDADE": "Não foi possível seguir por aqui"}

MAX_TEXTO = 2000
MAX_DETALHES = 4000


def data_br(iso: str | None) -> str:
    if not iso:
        return ""
    try:
        d = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    return (d.astimezone() if d.tzinfo else d).strftime("%d/%m/%Y %H:%M")


def data_curta(iso: str | None) -> str:
    """AAAA-MM-DD... -> DD/MM/AAAA (datas de compra, sem hora)."""
    partes = (iso or "")[:10].split("-")
    return "/".join(reversed(partes)) if len(partes) == 3 else ""


def atalho_por_chave(chave: str | None) -> tuple[str, str] | None:
    return ATALHOS.get(chave or "")


def visao_mensagem(m: Mensagem) -> dict[str, Any]:
    v: dict[str, Any] = {"autor": AUTOR[m.autor], "e_cliente": m.autor is Autor.CLIENTE,
                         "e_humano": m.autor is Autor.OPERADOR, "texto": m.texto, "quando": data_br(m.criado_em),
                         "desfecho": None, "proximos_passos": [], "avisos": []}
    meta = m.meta or {}
    if m.autor in (Autor.ATENDIMENTO, Autor.OPERADOR) and meta.get("desfecho") in DESFECHO:
        v["desfecho"] = DESFECHO[meta["desfecho"]]
        v["proximos_passos"] = [str(x) for x in meta.get("proximos_passos") or []]
        v["avisos"] = [str(x) for x in meta.get("avisos") or []]
    return v
