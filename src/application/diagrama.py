"""Diagrama de sequencia (Mermaid) do atendimento, gerado SOMENTE a partir dos eventos reais do trace.

Cada linha do diagrama corresponde a um evento gravado (nada e fixo ou presumido): se o trace nao tem classificacao,
o diagrama nao tem classificador. Etapas desconhecidas aparecem como nota, nunca sao descartadas.

Contrato dos eventos do operador (gravados no M8): `agente="operador:<id>"`, `decisao={"tipo", "justificativa"}`.

Seguranca: texto livre (relato do cliente, erros do modelo, justificativa do operador) entra no diagrama so como
RODAPE de rotulo saneado: sem quebra de linha, sem `;`, `#`, `%%`, `<`, `>` ou aspas, e truncado. Identificadores
de participantes vem de uma lista fixa ou de `\\w` apenas, entao um texto nao consegue criar linhas nem sintaxe.
"""
import re
from collections.abc import Sequence
from typing import Any

from src.ports.trace import TraceEvent

LIMITE_ROTULO = 90

_FIXOS = {
    "Cliente": "Cliente", "Atend": "Atendimento virtual", "Orq": "Fluxo (orquestrador)", "Clas": "Classificador",
    "Comp": "Compositor", "Op": "Operador",
}


def _r(valor: Any, limite: int = LIMITE_ROTULO) -> str:
    """Saneia um texto livre para uso dentro de um rotulo Mermaid."""
    t = str(valor if valor is not None else "")
    t = re.sub(r"\s+", " ", t)
    for velho, novo in ((";", ","), ("#", "nº"), ("%%", "%"), ("<", "‹"), (">", "›"), ('"', "'"), ("`", "'"),
                        ("\\", "/")):
        t = t.replace(velho, novo)
    t = t.strip()
    return t if len(t) <= limite else t[:limite - 1].rstrip() + "…"


def _lista(itens: Any) -> str:
    return ", ".join(_r(i, 40) for i in (itens or [])) if isinstance(itens, (list, tuple)) else _r(itens)


def _id_area(area: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", area)[:30] or "area"


class _Montagem:
    def __init__(self) -> None:
        self.participantes: dict[str, str] = {}
        self.linhas: list[str] = []

    def p(self, chave: str, rotulo: str | None = None) -> str:
        if chave not in self.participantes:
            self.participantes[chave] = _r(rotulo or _FIXOS.get(chave, chave), 60)
        return chave

    def msg(self, de: str, seta: str, para: str, texto: str) -> None:
        self.linhas.append(f"{self.p(de)}{seta}{self.p(para)}: {_r(texto)}")

    def nota(self, sobre: Sequence[str], texto: str) -> None:
        self.linhas.append(f"Note over {','.join(self.p(s) for s in sobre)}: {_r(texto)}")


def _sub(m: _Montagem, area: str) -> str:
    chave = "SA_" + _id_area(area)
    return m.p(chave, f"Subagente {area}")


def _evento(m: _Montagem, e: TraceEvent) -> None:
    d, agente, etapa = e.decisao or {}, e.agente, e.etapa

    if etapa == "atendimento_aberto":
        m.nota(["Cliente"], "atendimento aberto")
    elif etapa == "atendimento_reaberto":
        m.nota(["Cliente"], "atendimento reaberto pelo cliente")
    elif etapa == "mensagem_cliente":
        atalho = (e.entrada_projetada or {}).get("atalho")
        m.msg("Cliente", "->>", "Atend", "mensagem" + (f" (atalho: {_r(atalho, 40)})" if atalho else ""))
        if d.get("retida_para_operador"):
            m.nota(["Atend", "Op"], "mensagem retida para o operador (atendimento com o humano)")
    elif etapa == "atendimento_decisao":
        acao = d.get("acao")
        if e.erros:
            m.nota(["Atend"], "FALHA: " + _lista(e.erros))
        elif acao == "consultar_pedido":
            achado = "encontrado" if d.get("encontrado") else "não encontrado"
            m.msg("Atend", "->>", "Atend", "consultar pedido (" + achado + ")")
        elif acao == "responder_ao_cliente":
            falta = d.get("dado_faltante")
            m.msg("Atend", "-->>", "Cliente", "responde" + (f" (dado faltante: {_r(falta, 50)})" if falta else ""))
        else:
            m.nota(["Atend"], f"decisão registrada: {_r(acao or 'sem ação')}")
    elif etapa == "ticket_recebido":
        m.msg("Atend", "->>", "Orq", "abre a análise do caso")
    elif etapa == "classificacao":
        m.msg("Orq", "->>", "Clas", "classificar o relato")
        if e.erros:
            m.msg("Clas", "--x", "Orq", "erro: " + _lista(e.erros))
        elif d.get("sem_rota"):
            m.msg("Clas", "-->>", "Orq", "sem rota (nenhuma área acionada)")
        else:
            extra = ", baixa confiança" if d.get("baixa_confianca") else ""
            m.msg("Clas", "-->>", "Orq", f"áreas: {_lista(d.get('areas'))}{extra}")
    elif etapa == "verificacao_base":
        if e.erros:
            m.nota(["Orq"], "falha ao conferir a rota na base: " + _lista(e.erros))
        else:
            lacunas = sorted({str(g.get("tipo", "?")) for g in e.gaps})
            m.nota(["Orq"], f"rota conferida na base: {len(e.chunks)} casos"
                   + (f", lacunas: {_lista(lacunas)}" if lacunas else ", sem conflito"))
    elif agente.startswith("subagente:") and etapa == "subagente":
        area = agente.split(":", 1)[1]
        sa = _sub(m, area)
        m.msg("Orq", "->>", sa, "parecer sobre o caso")
        if e.erros:
            m.msg(sa, "--x", "Orq", "erro: " + _lista(e.erros))
        else:
            n, usados = len(e.chunks), sum(1 for c in e.chunks if c.usado)
            rotulo_chunks = f"{n} {'trecho' if n == 1 else 'trechos'} ({usados} {'citado' if usados == 1 else 'citados'})"
            lacunas = sorted({str(g.get("tipo", "?")) for g in e.gaps})
            m.msg(sa, "-->>", "Orq", f"{_r(e.status or d.get('status_sugerido') or 'sem status', 30)}, {rotulo_chunks}"
                  + (f", lacunas: {_lista(lacunas)}" if lacunas else ""))
    elif etapa == "composicao":
        m.msg("Orq", "->>", "Comp", "compor a resposta")
        if e.erros:
            m.msg("Comp", "--x", "Orq", "erro: " + _lista(e.erros))
        else:
            m.msg("Comp", "-->>", "Orq", f"desfecho {_r(d.get('desfecho') or '?', 30)}, status {_r(e.status or '?', 30)}")
    elif etapa == "status_final":
        m.msg("Orq", "-->>", "Atend", f"status final {_r(e.status or '?', 30)}")
        if e.erros:
            m.nota(["Orq"], "erros do fluxo: " + _lista(e.erros))
    elif etapa == "analise_acionada":
        extra = " (com orientação do operador)" if d.get("tem_orientacao_do_operador") else ""
        m.nota(["Atend", "Orq"], f"análise acionada: {_r(e.status or '?', 30)}{extra}")
    elif etapa == "entrega_resposta":
        if e.erros or d.get("enquadramento") is False:
            m.nota(["Atend"], "enquadramento descartado: " + (_lista(e.erros) if e.erros else "sem detalhe"))
        else:
            m.msg("Atend", "->>", "Atend", "enquadrar a resposta (abertura e fecho)")
    elif etapa == "turno_concluido":
        motivos = d.get("motivos_pausa") or []
        if d.get("resposta_entregue"):
            m.msg("Atend", "-->>", "Cliente", f"resposta entregue ({_r(e.status or '?', 30)})")
        if motivos:
            m.msg("Atend", "-)", "Op", "caso pausado: " + _lista(motivos))
        if not d.get("resposta_entregue") and not motivos:
            m.nota(["Atend"], "turno concluído sem resposta ao cliente")
    elif etapa == "resultado_retido_por_concorrencia":
        m.nota(["Atend", "Op"], "resposta retida: o atendimento foi alterado durante o processamento")
    elif agente.startswith("operador"):
        quem = agente.split(":", 1)[1] if ":" in agente else "?"
        tipo, just = d.get("tipo") or etapa, d.get("justificativa")
        m.msg("Op", "->>", "Atend", f"{_r(tipo, 30)} ({_r(quem, 30)})" + (f": {_r(just, 60)}" if just else ""))
    else:
        m.nota(["Orq"], f"{_r(agente, 40)} / {_r(etapa, 40)}")


def diagrama_de_sequencia(eventos: Sequence[TraceEvent]) -> str:
    m = _Montagem()
    turnos = sum(1 for e in eventos if e.etapa == "mensagem_cliente")     # cada mensagem do cliente abre um turno
    numerar, n = turnos > 1, 0
    for e in eventos:
        if numerar and e.etapa == "mensagem_cliente":
            n += 1
            m.nota(["Cliente", "Atend"], f"turno {n}")
        _evento(m, e)
    if not eventos:
        m.nota(["Cliente"], "Nenhum evento registrado para este atendimento")
    ordem = ["Cliente", "Atend", "Orq", "Clas"]
    chaves = [k for k in ordem if k in m.participantes] + [k for k in m.participantes if k.startswith("SA_")]
    chaves += [k for k in ("Comp", "Op") if k in m.participantes]
    cab = ["sequenceDiagram", "    autonumber"] + [f"    participant {k} as {m.participantes[k]}" for k in chaves]
    return "\n".join(cab + [f"    {l}" for l in m.linhas]) + "\n"
