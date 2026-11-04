"""Casos de uso de LEITURA do operador (fila e detalhe). Diferente do cliente, o operador ve todos os atendimentos
e o trace completo; as acoes de decisao (HITL) ficam em casos de uso proprios (M8)."""
from pydantic import BaseModel, ConfigDict

from src.application.diagrama import diagrama_de_sequencia
from src.domain.atendimento import (AcaoOperador, Atendimento, Cliente, Mensagem, Modo, Pedido, Proposta,
                                    StatusAtendimento)
from src.domain.errors import AtendimentoNaoEncontrado
from src.ports.repositorios import AtendimentoRepository, ClienteRepository, PedidoRepository
from src.ports.trace import TraceEvent, TracePort


def areas_do_trace(eventos: list[TraceEvent]) -> list[str]:
    """Areas realmente acionadas: um evento de subagente por area no trace (nunca presumidas)."""
    vistas: dict[str, None] = {}
    for e in eventos:
        if e.agente.startswith("subagente:"):
            vistas[e.agente.split(":", 1)[1]] = None
    return list(vistas)


class LinhaFila(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    cliente_id: str
    cliente_nome: str
    pedido_id: str | None
    pedido_produto: str | None
    status: StatusAtendimento
    modo: Modo
    operador_id: str | None
    criado_em: str
    atualizado_em: str
    areas: list[str]
    pendente: bool                    # aguarda decisao do operador (pausa ou proposta ainda nao resolvida)
    total_mensagens: int


class ListarFila:
    def __init__(self, atendimentos: AtendimentoRepository, clientes: ClienteRepository, pedidos: PedidoRepository,
                 trace: TracePort):
        self._at, self._clientes, self._pedidos, self._trace = atendimentos, clientes, pedidos, trace

    def executar(self, status: StatusAtendimento | None = None, modo: Modo | None = None, area: str | None = None,
                 busca: str | None = None, so_pendentes: bool = False) -> list[LinhaFila]:
        nomes = {c.id: c.nome for c in self._clientes.listar()}
        linhas: list[LinhaFila] = []
        for a in self._at.listar(status=status):
            if modo is not None and a.modo is not modo:
                continue
            pedido = self._pedidos.obter(a.pedido_id, a.cliente_id) if a.pedido_id else None
            areas = areas_do_trace(self._trace.read(a.id))
            if area and area not in areas:
                continue
            pendente = a.status is StatusAtendimento.AGUARDANDO_OPERADOR or self._at.proposta_pendente(a.id) is not None
            if so_pendentes and not pendente:
                continue
            linha = LinhaFila(id=a.id, cliente_id=a.cliente_id, cliente_nome=nomes.get(a.cliente_id, a.cliente_id),
                              pedido_id=a.pedido_id, pedido_produto=pedido.produto if pedido else None, status=a.status,
                              modo=a.modo, operador_id=a.operador_id, criado_em=a.criado_em, atualizado_em=a.atualizado_em,
                              areas=areas, pendente=pendente, total_mensagens=len(self._at.mensagens(a.id)))
            if busca and not _casa(busca, linha):
                continue
            linhas.append(linha)
        # quem espera decisao humana vem primeiro; dentro de cada grupo, o mais recentemente atualizado
        linhas.sort(key=lambda l: l.atualizado_em, reverse=True)
        linhas.sort(key=lambda l: l.status is not StatusAtendimento.AGUARDANDO_OPERADOR)
        return linhas


def _casa(busca: str, l: LinhaFila) -> bool:
    b = busca.strip().casefold()
    return any(b in (campo or "").casefold() for campo in (l.id, l.cliente_nome, l.pedido_produto))


class DetalheOperador(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    atendimento: Atendimento
    cliente: Cliente
    pedido: Pedido | None
    mensagens: list[Mensagem]
    proposta: Proposta | None
    acoes: list[AcaoOperador]
    eventos: list[TraceEvent]
    diagrama: str


class DetalharAtendimento:
    def __init__(self, atendimentos: AtendimentoRepository, clientes: ClienteRepository, pedidos: PedidoRepository,
                 trace: TracePort):
        self._at, self._clientes, self._pedidos, self._trace = atendimentos, clientes, pedidos, trace

    def executar(self, atendimento_id: str) -> DetalheOperador:
        a = self._at.obter(atendimento_id)
        if a is None:
            raise AtendimentoNaoEncontrado(f"atendimento {atendimento_id} não encontrado")
        cliente = self._clientes.obter(a.cliente_id) or Cliente(id=a.cliente_id, nome=a.cliente_id)
        eventos = self._trace.read(a.id)
        return DetalheOperador(
            atendimento=a, cliente=cliente, pedido=self._pedidos.obter(a.pedido_id, a.cliente_id) if a.pedido_id else None,
            mensagens=self._at.mensagens(a.id), proposta=self._at.proposta_pendente(a.id), acoes=self._at.acoes(a.id),
            eventos=eventos, diagrama=diagrama_de_sequencia(eventos))
