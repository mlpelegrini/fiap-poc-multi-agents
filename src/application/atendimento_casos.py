"""Casos de uso de pedidos e atendimento. Rotas web e o Agente de Atendimento so chamam estes casos.

Isolamento: toda consulta exige o `cliente_id` do dono; pedido/atendimento de outro cliente e inexistente dao
o MESMO erro, para nao revelar que existem.
"""
from pydantic import BaseModel, ConfigDict

from src.domain.atendimento import (Atendimento, EventoRastreio, Mensagem, PedidoPublico, StatusAtendimento,
                                    StatusPedido, publico)
from src.domain.errors import AtendimentoNaoEncontrado, ClienteNaoEncontrado, PedidoNaoEncontrado
from src.ports.repositorios import AtendimentoRepository, ClienteRepository, PedidoRepository
from src.ports.trace import TraceEvent, TracePort

EXECUCAO_ATENDIMENTO = "atendimento"


class Rastreio(BaseModel):
    model_config = ConfigDict(frozen=True)
    pedido: PedidoPublico
    eventos: list[EventoRastreio]


class AtendimentoResumo(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    pedido_id: str | None
    pedido_produto: str | None
    status: StatusAtendimento
    criado_em: str
    total_mensagens: int = 0


class ListarPedidos:
    def __init__(self, pedidos: PedidoRepository):
        self._pedidos = pedidos

    def executar(self, cliente_id: str, status: StatusPedido | None = None) -> list[PedidoPublico]:
        return [publico(p) for p in self._pedidos.listar(cliente_id, status)]


class ConsultarRastreio:
    def __init__(self, pedidos: PedidoRepository):
        self._pedidos = pedidos

    def executar(self, cliente_id: str, pedido_id: str) -> Rastreio:
        p = self._pedidos.obter(pedido_id, cliente_id)
        if p is None:
            raise PedidoNaoEncontrado(f"pedido {pedido_id} não encontrado")
        return Rastreio(pedido=publico(p), eventos=self._pedidos.rastreio(pedido_id, cliente_id))


class AbrirAtendimento:
    def __init__(self, clientes: ClienteRepository, pedidos: PedidoRepository, atendimentos: AtendimentoRepository,
                 trace: TracePort):
        self._clientes, self._pedidos, self._atendimentos, self._trace = clientes, pedidos, atendimentos, trace

    def executar(self, cliente_id: str, pedido_id: str | None) -> Atendimento:
        if self._clientes.obter(cliente_id) is None:
            raise ClienteNaoEncontrado(f"cliente {cliente_id} não encontrado")
        if pedido_id is not None and self._pedidos.obter(pedido_id, cliente_id) is None:
            raise PedidoNaoEncontrado(f"pedido {pedido_id} não encontrado")
        a = self._atendimentos.criar(cliente_id, pedido_id)
        self._trace.record(TraceEvent(execucao=EXECUCAO_ATENDIMENTO, ticket_id=a.id, agente="orquestrador",
                                      etapa="atendimento_aberto", status=a.status.value,
                                      entrada_projetada={"cliente_id": cliente_id, "pedido_id": pedido_id}))
        return a


class ListarAtendimentos:
    def __init__(self, atendimentos: AtendimentoRepository, pedidos: PedidoRepository):
        self._atendimentos, self._pedidos = atendimentos, pedidos

    def executar(self, cliente_id: str) -> list[AtendimentoResumo]:
        out = []
        for a in self._atendimentos.listar_do_cliente(cliente_id):
            p = self._pedidos.obter(a.pedido_id, cliente_id) if a.pedido_id else None
            out.append(AtendimentoResumo(id=a.id, pedido_id=a.pedido_id, pedido_produto=p.produto if p else None,
                                         status=a.status, criado_em=a.criado_em,
                                         total_mensagens=len(self._atendimentos.mensagens(a.id))))
        return out


class ObterAtendimento:
    def __init__(self, atendimentos: AtendimentoRepository):
        self._atendimentos = atendimentos

    def executar(self, cliente_id: str, atendimento_id: str) -> tuple[Atendimento, list[Mensagem]]:
        a = self._atendimentos.obter_do_cliente(atendimento_id, cliente_id)
        if a is None:
            raise AtendimentoNaoEncontrado(f"atendimento {atendimento_id} não encontrado")
        return a, self._atendimentos.mensagens(a.id)


class ReabrirAtendimento:
    def __init__(self, atendimentos: AtendimentoRepository, trace: TracePort):
        self._atendimentos, self._trace = atendimentos, trace

    def executar(self, cliente_id: str, atendimento_id: str) -> Atendimento:
        a = self._atendimentos.obter_do_cliente(atendimento_id, cliente_id)
        if a is None:
            raise AtendimentoNaoEncontrado(f"atendimento {atendimento_id} não encontrado")
        novo = a.transitar(StatusAtendimento.ABERTO)          # TransicaoInvalida se nao estiver ENCERRADO
        self._atendimentos.salvar(novo, versao_esperada=a.versao)   # ConflitoDeVersao se alguem mexeu antes
        self._trace.record(TraceEvent(execucao=EXECUCAO_ATENDIMENTO, ticket_id=a.id, agente="orquestrador",
                                      etapa="atendimento_reaberto", status=novo.status.value,
                                      entrada_projetada={"cliente_id": cliente_id}))
        return novo


class IniciarAtendimento:
    """Escolher um pedido/atalho gera o protocolo. Para nao acumular atendimentos vazios a cada clique, reaproveita
    um atendimento do MESMO cliente e pedido que ainda esta ABERTO e sem nenhuma mensagem."""

    def __init__(self, clientes: ClienteRepository, pedidos: PedidoRepository, atendimentos: AtendimentoRepository,
                 trace: TracePort):
        self._pedidos, self._atendimentos = pedidos, atendimentos
        self._abrir = AbrirAtendimento(clientes, pedidos, atendimentos, trace)

    def executar(self, cliente_id: str, pedido_id: str | None) -> Atendimento:
        if pedido_id is not None and self._pedidos.obter(pedido_id, cliente_id) is None:
            raise PedidoNaoEncontrado(f"pedido {pedido_id} não encontrado")
        for a in self._atendimentos.listar_do_cliente(cliente_id):
            if (a.pedido_id == pedido_id and a.status is StatusAtendimento.ABERTO
                    and not self._atendimentos.mensagens(a.id)):
                return a
        return self._abrir.executar(cliente_id, pedido_id)
