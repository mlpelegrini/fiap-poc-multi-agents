from src.domain.models import Ticket
from src.domain.resposta import Desfecho, RespostaUsuario
from src.domain.status import TicketStatus
from src.ports.ticket_handler import TicketResult


class FakeHandler:
    """Handler de entrada roteirizado so para testar interfaces (CLI); NUNCA usado em producao."""

    def __init__(self, status: TicketStatus = TicketStatus.AGUARDANDO_CLIENTE, areas=("entrega",)):
        self.status, self.areas = status, list(areas)
        self.recebidos: list[tuple[Ticket, frozenset[str]]] = []

    def handle(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> TicketResult:
        self.recebidos.append((ticket, excluir_ids))
        desfecho = {TicketStatus.RESOLVIDO: Desfecho.SOLUCAO,
                    TicketStatus.AGUARDANDO_CLIENTE: Desfecho.INSTRUCOES}.get(self.status, Desfecho.IMPOSSIBILIDADE)
        passos = [] if self.status is TicketStatus.RESOLVIDO else ["Envie o numero do pedido."]
        return TicketResult(
            ticket_id=ticket.id, execucao="exec-fake", status=self.status, areas=self.areas,
            resposta=RespostaUsuario(status=self.status, desfecho=desfecho, mensagem="Mensagem de teste.",
                                     proximos_passos=passos, avisos=["Aviso de teste."]))
