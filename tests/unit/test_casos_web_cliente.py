"""Casos de uso que a web do cliente usa: identificar cliente e iniciar atendimento (reaproveita o vazio, sem acumular)."""
import pytest

from src.application.atendimento_casos import IniciarAtendimento, ListarAtendimentos
from src.application.identificacao import IdentificarCliente, ListarClientes
from src.domain.atendimento import Autor, Cliente, Mensagem, Pedido, StatusPedido
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import ClienteNaoEncontrado, PedidoNaoEncontrado
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace


@pytest.fixture
def mundo():
    r = criar_repositorios_fake()
    for c in ("C1", "C2"):
        r.clientes.salvar(Cliente(id=c, nome=f"Cliente {c}"))
    for pid, cid in (("P1", "C1"), ("P2", "C1"), ("P9", "C2")):
        r.pedidos.salvar(Pedido(id=pid, cliente_id=cid, produto="Mouse", valor_centavos=1000, data_compra="2026-05-01",
                                status=StatusPedido.ENTREGUE))
    return r, InMemoryTrace()


def iniciar(r, trace):
    return IniciarAtendimento(r.clientes, r.pedidos, r.atendimentos, trace)


def test_listar_clientes_e_identificar():
    r = criar_repositorios_fake()
    r.clientes.salvar(Cliente(id="C1", nome="Ana"))
    assert [c.id for c in ListarClientes(r.clientes).executar()] == ["C1"]
    assert IdentificarCliente(r.clientes).executar("C1").nome == "Ana"
    with pytest.raises(ClienteNaoEncontrado):
        IdentificarCliente(r.clientes).executar("C404")


def test_iniciar_cria_atendimento_com_protocolo_e_registra_no_trace(mundo):
    r, trace = mundo
    a = iniciar(r, trace).executar("C1", "P1")
    assert a.id.startswith("QC-") and a.pedido_id == "P1" and a.status is SA.ABERTO
    assert [e.etapa for e in trace.read(a.id)] == ["atendimento_aberto"]


def test_iniciar_de_novo_para_o_mesmo_pedido_reaproveita_o_atendimento_ainda_vazio(mundo):
    r, trace = mundo
    a1 = iniciar(r, trace).executar("C1", "P1")
    a2 = iniciar(r, trace).executar("C1", "P1")
    assert a1.id == a2.id and len(r.atendimentos.listar_do_cliente("C1")) == 1


def test_pedido_diferente_ou_sem_pedido_gera_outro_atendimento(mundo):
    r, trace = mundo
    ids = {iniciar(r, trace).executar("C1", p).id for p in ("P1", "P2", None)}
    assert len(ids) == 3


def test_atendimento_que_ja_tem_conversa_nao_e_reaproveitado(mundo):
    r, trace = mundo
    a1 = iniciar(r, trace).executar("C1", "P1")
    r.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a1.id, autor=Autor.CLIENTE, texto="oi"))
    assert iniciar(r, trace).executar("C1", "P1").id != a1.id


def test_nunca_reaproveita_atendimento_de_outro_cliente(mundo):
    r, trace = mundo
    a_outro = iniciar(r, trace).executar("C2", None)
    assert iniciar(r, trace).executar("C1", None).id != a_outro.id


def test_pedido_de_outro_cliente_e_recusado_como_inexistente(mundo):
    r, trace = mundo
    with pytest.raises(PedidoNaoEncontrado):
        iniciar(r, trace).executar("C1", "P9")
    assert r.atendimentos.listar_do_cliente("C1") == []


def test_resumo_informa_quantas_mensagens_o_atendimento_tem(mundo):
    r, trace = mundo
    a = iniciar(r, trace).executar("C1", "P1")
    assert ListarAtendimentos(r.atendimentos, r.pedidos).executar("C1")[0].total_mensagens == 0
    r.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="oi"))
    assert ListarAtendimentos(r.atendimentos, r.pedidos).executar("C1")[0].total_mensagens == 1
