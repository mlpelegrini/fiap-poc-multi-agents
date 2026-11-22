"""Apresentacao para o OPERADOR: rotulos e visoes do trace, da proposta retida e das acoes. Aqui (e so aqui) podem
aparecer agentes internos, chunks, scores e motivos de pausa. Todo texto sai pelos templates com autoescape."""
import json
from datetime import datetime
from typing import Any

from src.application.acoes_operador import resposta_aprovavel
from src.domain.atendimento import AcaoOperador, Autor, Mensagem, Modo, Proposta, StatusAtendimento
from src.ports.trace import TraceEvent

STATUS = {
    StatusAtendimento.ABERTO: "Aberto",
    StatusAtendimento.EM_PROCESSAMENTO: "Em processamento",
    StatusAtendimento.AGUARDANDO_OPERADOR: "Aguardando operador",
    StatusAtendimento.RESPONDIDO: "Respondido",
    StatusAtendimento.ENCERRADO: "Encerrado",
}
MODO = {Modo.AUTOMATICO: "Automático", Modo.OPERADOR: "Com operador"}
AUTOR = {Autor.CLIENTE: "Cliente", Autor.ATENDIMENTO: "Atendimento virtual", Autor.OPERADOR: "Operador"}

ETAPAS = {
    "atendimento_aberto": "Atendimento aberto",
    "atendimento_reaberto": "Atendimento reaberto",
    "mensagem_cliente": "Mensagem do cliente",
    "atendimento_decisao": "Decisão do Agente de Atendimento",
    "analise_acionada": "Análise do caso acionada",
    "entrega_resposta": "Enquadramento da resposta",
    "ticket_recebido": "Caso recebido pelo fluxo",
    "classificacao": "Classificação",
    "verificacao_base": "Rota conferida na base",
    "subagente": "Parecer da área",
    "composicao": "Composição da resposta",
    "status_final": "Status final do fluxo",
    "turno_concluido": "Turno concluído",
    "resultado_retido_por_concorrencia": "Resposta retida (atendimento alterado durante o turno)",
    "acao_operador": "Ação do operador",
}

LIMITE_RESUMO = 160


def hora(iso: str | None) -> str:
    try:
        d = datetime.fromisoformat(iso or "")
    except ValueError:
        return ""
    return (d.astimezone() if d.tzinfo else d).strftime("%d/%m %H:%M:%S")


def json_legivel(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)


def _curto(texto: Any, limite: int = LIMITE_RESUMO) -> str:
    t = " ".join(str(texto or "").split())
    return t if len(t) <= limite else t[:limite - 1].rstrip() + "…"


def _resumo(e: TraceEvent) -> str:
    d, ent = e.decisao or {}, e.entrada_projetada or {}
    if e.etapa == "mensagem_cliente":
        return _curto(ent.get("texto"))
    if e.etapa == "classificacao":
        return "sem rota" if d.get("sem_rota") else "áreas: " + ", ".join(d.get("areas") or [])
    if e.etapa == "subagente":
        return _curto(d.get("conclusao"))
    if e.etapa == "verificacao_base":
        return "conflito com a rota" if e.gaps else ("falha" if e.erros else "sem conflito")
    if e.etapa == "composicao":
        return f"desfecho: {d.get('desfecho')}" if d.get("desfecho") else ""
    if e.etapa == "status_final":
        return _curto(d.get("mensagem_ao_usuario"))
    if e.etapa == "turno_concluido":
        motivos = d.get("motivos_pausa") or []
        return ("pausado: " + ", ".join(motivos)) if motivos else ("resposta entregue" if d.get("resposta_entregue") else "")
    if e.etapa == "atendimento_decisao":
        return str(d.get("acao") or "")
    return ""


def visao_evento(e: TraceEvent) -> dict[str, Any]:
    return {
        "quando": hora(e.ts), "agente": e.agente, "etapa": e.etapa, "rotulo": ETAPAS.get(e.etapa, e.etapa),
        "status": e.status, "erros": list(e.erros), "resumo": _resumo(e),
        "gaps": [f"{g.get('tipo', '?')}: {g.get('descricao', '')}".rstrip(": ") for g in e.gaps],
        "chunks": [{"id": c.id, "score": f"{c.score:.2f}".replace(".", ","), "linha": c.linha_csv, "classe": c.classe,
                    "usado": c.usado, "texto": c.texto} for c in e.chunks],
        "tool_calls": [{"nome": t.name, "id": t.id, "json": json_legivel(t.arguments)} for t in e.tool_calls],
        "entrada": json_legivel(e.entrada_projetada) if e.entrada_projetada else "",
        "decisao": json_legivel(e.decisao) if e.decisao else "",
        "tem_detalhes": bool(e.chunks or e.tool_calls or e.entrada_projetada or e.decisao or e.gaps),
    }


def grupos_do_trace(eventos: list[TraceEvent]) -> list[dict[str, Any]]:
    """Eventos agrupados por execucao (cada turno do cliente e uma execucao), na ordem em que ocorreram."""
    grupos: dict[str, list[TraceEvent]] = {}
    for e in eventos:
        grupos.setdefault(e.execucao, []).append(e)
    out, turno = [], 0
    for execucao, evs in grupos.items():
        if execucao == "atendimento":
            titulo = "Abertura e reabertura"
        elif evs[0].agente.startswith("operador"):
            titulo = "Ação do operador"
        elif any((e.decisao or {}).get("reanalise") or (e.decisao or {}).get("reanalise_por_rejeicao") for e in evs):
            titulo = "Reanálise após rejeição do operador"
        elif evs[0].etapa == "ticket_recebido":              # fluxo da fase 1: execucao propria, dentro do turno atual
            titulo = f"Fluxo de análise (fase 1) do turno {max(turno, 1)}"
        else:
            turno += 1
            titulo = f"Turno {turno}"
        out.append({"titulo": titulo, "execucao": execucao, "eventos": [visao_evento(e) for e in evs]})
    return out


def visao_mensagem(m: Mensagem) -> dict[str, Any]:
    return {"autor": AUTOR[m.autor], "classe": m.autor.value.lower(), "texto": m.texto, "quando": hora(m.criado_em),
            "desfecho": (m.meta or {}).get("desfecho"), "meta": json_legivel(m.meta) if m.meta else ""}


def visao_proposta(p: Proposta | None) -> dict[str, Any] | None:
    if p is None:
        return None
    c = p.conteudo or {}
    base = resposta_aprovavel(p)
    resposta = c.get("resposta") if isinstance(c.get("resposta"), dict) else None
    retida = c.get("resposta_do_agente") if isinstance(c.get("resposta_do_agente"), dict) else None
    return {"id": p.id, "quando": hora(p.criado_em), "execucao": p.execucao, "motivos": [str(x) for x in c.get("motivos") or []],
            "erro": c.get("erro"), "status": c.get("status"), "areas": [str(x) for x in c.get("areas") or []],
            "resposta": resposta, "resposta_retida": retida, "bruto": json_legivel(c),
            "aprovavel": base is not None, "texto_base": base["texto"] if base else ""}


def visao_acao(a: AcaoOperador) -> dict[str, Any]:
    return {"quando": hora(a.criado_em), "operador": a.operador, "tipo": a.tipo.value, "justificativa": a.justificativa,
            "orientacao": a.orientacao, "original": json_legivel(a.original) if a.original is not None else "",
            "editado": json_legivel(a.editado) if a.editado is not None else ""}
