"""Servico (casos de uso) ligado a repositorios/eventos em memoria, so para testes da camada web."""
from types import SimpleNamespace

from src.application.atendimento_casos import (AbrirAtendimento, ConsultarRastreio, IniciarAtendimento,
                                               ListarAtendimentos, ListarPedidos, ObterAtendimento, ReabrirAtendimento)
from src.application.enviar_mensagem import EnviarMensagem
from src.application.acoes_operador import AcoesDoOperador
from src.application.operador import DetalharAtendimento, ListarFila
from src.application.identificacao import IdentificarCliente, ListarClientes
from src.domain.atendimento import Cliente, EventoRastreio, Pedido, StatusPedido
from tests.fakes.eventos import EventosFake
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace


def servico_fake(agente):
    r = criar_repositorios_fake()
    for cid, nome in (("C1", "Ana"), ("C2", "Bruno")):
        r.clientes.salvar(Cliente(id=cid, nome=nome))
    pedidos = [("P1", "C1", "Mouse sem fio", "2026-05-01", StatusPedido.ENTREGUE),
               ("P2", "C1", "Teclado mecanico", "2026-06-10", StatusPedido.AGUARDANDO_ENTREGA),
               ("P9", "C2", "Monitor secreto do Bruno", "2026-04-01", StatusPedido.ENTREGUE)]
    for pid, cid, prod, data, st in pedidos:
        r.pedidos.salvar(Pedido(id=pid, cliente_id=cid, produto=prod, valor_centavos=12990, data_compra=data, status=st,
                                vendedor="Loja Alfa"))
    r.pedidos.salvar_rastreio([EventoRastreio(pedido_id="P1", data="2026-05-02", descricao="Pedido postado"),
                               EventoRastreio(pedido_id="P1", data="2026-05-05", descricao="Entregue ao destinatario")])
    trace, bus = InMemoryTrace(), EventosFake()
    return SimpleNamespace(
        repos=r, trace=trace, eventos=bus,
        abrir=AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace),
        iniciar=IniciarAtendimento(r.clientes, r.pedidos, r.atendimentos, trace),
        enviar=EnviarMensagem(r.clientes, r.pedidos, r.atendimentos, agente, trace, bus),
        listar_pedidos=ListarPedidos(r.pedidos), rastreio=ConsultarRastreio(r.pedidos),
        listar_atendimentos=ListarAtendimentos(r.atendimentos, r.pedidos), obter=ObterAtendimento(r.atendimentos),
        reabrir=ReabrirAtendimento(r.atendimentos, trace), identificar=IdentificarCliente(r.clientes),
        listar_clientes=ListarClientes(r.clientes),
        acoes=AcoesDoOperador(r.clientes, r.pedidos, r.atendimentos, agente, trace, bus),
        fila=ListarFila(r.atendimentos, r.clientes, r.pedidos, trace),
        detalhar=DetalharAtendimento(r.atendimentos, r.clientes, r.pedidos, trace))
