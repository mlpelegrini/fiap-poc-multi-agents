"""Casos de uso de pedidos e atendimento (sobre os fakes de repositorio): isolamento e trace."""
import pytest

from src.application.atendimento_casos import (AbrirAtendimento, ConsultarRastreio, ListarAtendimentos, ListarPedidos,
                                               ObterAtendimento, ReabrirAtendimento)
from src.domain.atendimento import (Autor, Cliente, EventoRastreio, Mensagem, Pedido, StatusAtendimento as SA,
                                    StatusPedido)
from src.domain.atendimento import TransicaoInvalida
from src.domain.errors import AtendimentoNaoEncontrado, ClienteNaoEncontrado, ConflitoDeVersao, PedidoNaoEncontrado
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace


@pytest.fixture
def ctx():
    r = criar_repositorios_fake()
    for c in ("C1", "C2"):
        r.clientes.salvar(Cliente(id=c, nome=f"Cliente {c}"))
    r.pedidos.salvar(Pedido(id="P1", cliente_id="C1", produto="Mouse", valor_centavos=1000, data_compra="2026-05-01",
                            status=StatusPedido.ENTREGUE, vendedor="Loja", origem_chamado_id="R00001"))
    r.pedidos.salvar(Pedido(id="P2", cliente_id="C1", produto="Teclado", valor_centavos=2000, data_compra="2026-06-01",
                            status=StatusPedido.AGUARDANDO_ENTREGA))
    r.pedidos.salvar(Pedido(id="P3", cliente_id="C2", produto="Fone", valor_centavos=3000, data_compra="2026-07-01",
                            status=StatusPedido.ENTREGUE))
    r.pedidos.salvar_rastreio([EventoRastreio(pedido_id="P2", data="2026-06-01", descricao="Pedido confirmado")])
    return r, InMemoryTrace()


# ---------- pedidos ----------
def test_listar_pedidos_devolve_so_os_do_cliente_sem_campos_internos(ctx):
    r, _ = ctx
    ps = ListarPedidos(r.pedidos).executar("C1")
    assert [p.id for p in ps] == ["P2", "P1"]
    assert not hasattr(ps[0], "origem_chamado_id") and "origem_chamado_id" not in ps[0].model_dump()
    assert ps[0].valor == "R$ 20,00"


def test_listar_pedidos_filtra_por_status(ctx):
    r, _ = ctx
    assert [p.id for p in ListarPedidos(r.pedidos).executar("C1", StatusPedido.ENTREGUE)] == ["P1"]


def test_rastreio_do_proprio_pedido(ctx):
    r, _ = ctx
    res = ConsultarRastreio(r.pedidos).executar("C1", "P2")
    assert res.pedido.id == "P2" and [e.descricao for e in res.eventos] == ["Pedido confirmado"]


def test_rastreio_de_pedido_alheio_e_inexistente_dao_o_mesmo_erro(ctx):
    r, _ = ctx
    uc = ConsultarRastreio(r.pedidos)
    with pytest.raises(PedidoNaoEncontrado) as alheio:
        uc.executar("C1", "P3")
    with pytest.raises(PedidoNaoEncontrado) as inexistente:
        uc.executar("C1", "NAO-EXISTE")
    assert str(alheio.value).replace("P3", "X") == str(inexistente.value).replace("NAO-EXISTE", "X")


# ---------- abrir atendimento ----------
def test_abrir_atendimento_para_pedido_proprio_registra_no_trace(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P1")
    assert a.status is SA.ABERTO and a.pedido_id == "P1" and a.cliente_id == "C1"
    (e,) = trace.read(a.id)
    assert (e.etapa, e.agente) == ("atendimento_aberto", "orquestrador")
    assert e.entrada_projetada == {"cliente_id": "C1", "pedido_id": "P1"}


def test_abrir_sem_pedido_para_outro_assunto(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", None)
    assert a.pedido_id is None


def test_abrir_para_pedido_de_outro_cliente_falha_e_nao_cria_atendimento(ctx):
    r, trace = ctx
    with pytest.raises(PedidoNaoEncontrado):
        AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P3")
    assert r.atendimentos.listar() == [] and trace.all == []


def test_abrir_com_cliente_inexistente_falha(ctx):
    r, trace = ctx
    with pytest.raises(ClienteNaoEncontrado):
        AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("CX", None)


def test_cada_abertura_gera_protocolo_unico(ctx):
    r, trace = ctx
    uc = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace)
    assert len({uc.executar("C1", "P1").id for _ in range(30)}) == 30


# ---------- listar / obter ----------
def test_meus_atendimentos_so_do_cliente_com_nome_do_produto(ctx):
    r, trace = ctx
    ab = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace)
    a1, _ = ab.executar("C1", "P1"), ab.executar("C2", "P3")
    resumos = ListarAtendimentos(r.atendimentos, r.pedidos).executar("C1")
    assert [(x.id, x.pedido_produto, x.status) for x in resumos] == [(a1.id, "Mouse", SA.ABERTO)]


def test_obter_atendimento_traz_mensagens_e_nega_acesso_de_outro_cliente(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P1")
    r.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="oi"))
    obter = ObterAtendimento(r.atendimentos)
    at, ms = obter.executar("C1", a.id)
    assert at.id == a.id and [m.texto for m in ms] == ["oi"]
    with pytest.raises(AtendimentoNaoEncontrado):
        obter.executar("C2", a.id)
    with pytest.raises(AtendimentoNaoEncontrado):
        obter.executar("C1", "QC-NAO-EXISTE")


# ---------- reabrir ----------
def test_reabrir_atendimento_encerrado_do_proprio_cliente(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P1")
    r.atendimentos.salvar(a.transitar(SA.ENCERRADO), a.versao)
    b = ReabrirAtendimento(r.atendimentos, trace).executar("C1", a.id)
    assert b.status is SA.ABERTO and r.atendimentos.obter(a.id).status is SA.ABERTO
    assert [e.etapa for e in trace.read(a.id)] == ["atendimento_aberto", "atendimento_reaberto"]


def test_reabrir_so_vale_para_encerrado_e_para_o_dono(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P1")
    uc = ReabrirAtendimento(r.atendimentos, trace)
    with pytest.raises(TransicaoInvalida):
        uc.executar("C1", a.id)
    r.atendimentos.salvar(a.transitar(SA.ENCERRADO), a.versao)
    with pytest.raises(AtendimentoNaoEncontrado):
        uc.executar("C2", a.id)
    assert r.atendimentos.obter(a.id).status is SA.ENCERRADO


def test_reabrir_com_versao_defasada_propaga_conflito(ctx):
    r, trace = ctx
    a = AbrirAtendimento(r.clientes, r.pedidos, r.atendimentos, trace).executar("C1", "P1")
    enc = a.transitar(SA.ENCERRADO)
    r.atendimentos.salvar(enc, a.versao)

    class Defasado:
        """Simula leitura antiga: outro ator mudou o atendimento entre a leitura e a escrita."""
        def __init__(self, base):
            self._b = base

        def __getattr__(self, n):
            return getattr(self._b, n)

        def obter_do_cliente(self, i, c):
            a0 = self._b.obter_do_cliente(i, c)
            self._b.salvar(a0.transitar(SA.ABERTO), a0.versao)   # outro ator reabriu antes
            return a0
    with pytest.raises(ConflitoDeVersao):
        ReabrirAtendimento(Defasado(r.atendimentos), trace).executar("C1", a.id)
