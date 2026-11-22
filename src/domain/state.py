"""Estado tipado por ticket e projecoes minimas de contexto por agente."""
from typing import Any

from pydantic import BaseModel, Field

from src.domain.area import Area
from src.domain.coherence import GAP_CLASSIFICACAO_INCERTA, gaps_bloqueantes
from src.domain.models import Gap, Ticket
from src.domain.parecer import Parecer
from src.domain.routing import RoutingDecision
from src.domain.status import TicketStatus
from src.domain.status_rules import consolidate_status, pior_de, validate_transition

# Unicos status possiveis quando o classificador nao chamou nenhuma tool (decididos com o compositor).
SEM_ROTA_STATUS = frozenset({TicketStatus.AGUARDANDO_CLIENTE, TicketStatus.IMPOSSIVEL,
                             TicketStatus.ESCALADO_HUMANO})


class TicketState(BaseModel):
    """Um estado por ticket; nunca compartilhado entre chamados."""
    ticket: Ticket
    status: TicketStatus = TicketStatus.EM_ANALISE
    routing: RoutingDecision | None = None
    pareceres: list[Parecer] = Field(default_factory=list)
    erros: list[str] = Field(default_factory=list)
    alertas_roteamento: list[Gap] = Field(default_factory=list)  # rota x categoria do cliente x base

    def _exigir_aberto(self) -> None:
        if self.status.is_final:
            raise ValueError(f"estado final {self.status.value} e imutavel")

    def set_routing(self, routing: RoutingDecision) -> None:
        self._exigir_aberto()
        self.routing = routing

    def add_parecer(self, parecer: Parecer) -> None:
        self._exigir_aberto()
        self.pareceres.append(parecer)

    def set_alertas_roteamento(self, gaps: list[Gap]) -> None:
        self._exigir_aberto()
        self.alertas_roteamento = list(gaps)

    def gaps_roteamento(self) -> list[Gap]:
        incerta = [GAP_CLASSIFICACAO_INCERTA] if self.routing is not None and self.routing.baixa_confianca() else []
        return [*incerta, *self.alertas_roteamento]

    def proposed_status(self) -> TicketStatus | None:
        """Status que o estado atual implica (funcao pura). None = sem rota: decidido com o compositor."""
        if not self.pareceres:
            return None
        status = consolidate_status(self.pareceres)
        if self.routing is not None:
            if self.routing.precisa_escalar and status is not TicketStatus.ERRO:
                status = pior_de(status, TicketStatus.ESCALADO_HUMANO)
            rota_incerta = self.routing.baixa_confianca() or gaps_bloqueantes(self.alertas_roteamento)
            if rota_incerta and status is TicketStatus.RESOLVIDO:
                status = TicketStatus.AGUARDANDO_CLIENTE
        return status

    def finalize(self, status: TicketStatus | None = None) -> TicketStatus:
        self._exigir_aberto()
        proposto = self.proposed_status()
        if proposto is None:
            if self.routing is None or not self.routing.sem_rota:
                self.erros.append("finalizado sem pareceres e sem decisao explicita de sem-rota")
                novo = TicketStatus.ERRO
            elif status not in SEM_ROTA_STATUS:
                raise ValueError(f"status {status} nao permitido sem rota; use um de "
                                 f"{sorted(s.value for s in SEM_ROTA_STATUS)}")
            else:
                novo = status
        else:
            if status is not None and status is not proposto:
                raise ValueError(f"status {status.value} difere do proposto {proposto.value}")
            novo = proposto
        validate_transition(self.status, novo)
        self.status = novo
        return novo

    def fail(self, motivo: str) -> None:
        self._exigir_aberto()
        self.erros.append(motivo)
        validate_transition(self.status, TicketStatus.ERRO)
        self.status = TicketStatus.ERRO


_CAMPOS_POR_AREA: dict[Area, tuple[str, ...]] = {
    Area.ENTREGA: ("texto", "produto", "vendedor"),
    Area.ARTIGO_PROIBIDO: ("texto", "produto", "vendedor"),
    Area.DEFEITO: ("texto", "produto", "vendedor", "tipo_vendedor"),
    Area.DIVERGENTE: ("texto", "produto", "vendedor", "tipo_vendedor"),
    Area.DEVOLUCAO_RESSARCIMENTO: ("texto", "produto", "vendedor", "tipo_vendedor", "tipo_cliente"),
}


# Vao a qualquer area, so quando existem: as politicas oficiais dependem deles (vigencia pela data de abertura,
# faixa de reembolso pelo valor, prazo de garantia pela categoria, teto e prazos pelo plano do cliente).
_CAMPOS_CONTEXTO = ("data_abertura", "valor_pago", "categoria_produto", "tipo_cliente",
                    "pedido_status", "data_compra", "orientacao_operador")


def project_for_agent(ticket: Ticket, area: Area) -> dict[str, Any]:
    """Campos da area + (so quando existem) contexto do pedido e orientacao do operador."""
    proj = {c: getattr(ticket, c) for c in _CAMPOS_POR_AREA[area]}
    proj.update({c: getattr(ticket, c) for c in _CAMPOS_CONTEXTO if getattr(ticket, c) is not None})
    return proj


def project_for_classifier(ticket: Ticket) -> dict[str, Any]:
    """So o que o classificador precisa; nao envia a categoria informada (evita ancoragem)."""
    return {"texto": ticket.texto, "produto": ticket.produto}


def project_for_composer(ticket: Ticket, pareceres: list[Parecer],
                         status: TicketStatus | None) -> dict[str, Any]:
    """Sem texto cru do RAG: so conclusoes, acoes, lacunas e as fontes citadas."""
    contexto: dict[str, Any] = {}
    pedido = {c: getattr(ticket, c) for c in ("pedido_status", "data_compra") if getattr(ticket, c) is not None}
    if pedido:
        contexto["contexto_do_pedido"] = pedido
    if ticket.orientacao_operador is not None:
        contexto["orientacao_operador"] = ticket.orientacao_operador
    return {
        **contexto,
        "ticket_texto": ticket.texto,
        "status": status.value if status else "A_DECIDIR",
        "pareceres": [{
            "area": p.area.value,
            "conclusao": p.conclusao,
            "status": p.status_sugerido.value,
            "acoes_cliente": p.acoes_cliente,
            "lacunas": [{"tipo": g.tipo.value, "descricao": g.descricao} for g in p.gaps],
            "n_casos_consultados": len(p.evidencias),
        } for p in pareceres],
    }
