"""Mesmo conjunto de testes contra os fakes e contra os repositorios SQLite e PostgreSQL reais."""
import threading

import pytest

from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.domain.atendimento import AcaoOperador, Autor, Cliente, EventoRastreio, Mensagem, Pedido, StatusPedido, TipoAcao
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import AtendimentoInexistente, ConflitoDeVersao
from tests.fakes.repositorios import criar_repositorios_fake


@pytest.fixture(params=["fake", "sqlite", "postgres"])
def repos(request, tmp_path):
    if request.param == "fake":
        return criar_repositorios_fake()
    if request.param == "postgres":
        from src.adapters.postgres_repositorios import criar_repositorios_postgres
        return criar_repositorios_postgres(request.getfixturevalue("banco_pg"))
    return criar_repositorios_sqlite(tmp_path / "qc.db")


def pedido(id, cliente, data="2026-05-01", status=StatusPedido.ENTREGUE, **kw):
    return Pedido(id=id, cliente_id=cliente, produto="Mouse", valor_centavos=1000, data_compra=data, status=status, **kw)


@pytest.fixture
def base(repos):
    for c in ("C1", "C2"):
        repos.clientes.salvar(Cliente(id=c, nome=f"Cliente {c}"))
    repos.pedidos.salvar(pedido("P1", "C1", "2026-05-01", origem_chamado_id="R00001"))
    repos.pedidos.salvar(pedido("P2", "C1", "2026-06-01", StatusPedido.AGUARDANDO_ENTREGA))
    repos.pedidos.salvar(pedido("P3", "C2", "2026-07-01"))
    return repos


# ---------- clientes ----------
def test_cliente_salvar_obter_listar(base):
    assert base.clientes.obter("C1") == Cliente(id="C1", nome="Cliente C1")
    assert base.clientes.obter("X") is None
    assert [c.id for c in base.clientes.listar()] == ["C1", "C2"]


# ---------- pedidos: isolamento por cliente ----------
def test_pedidos_listados_so_do_cliente_do_mais_recente_ao_mais_antigo(base):
    assert [p.id for p in base.pedidos.listar("C1")] == ["P2", "P1"]
    assert [p.id for p in base.pedidos.listar("C2")] == ["P3"]


def test_filtro_por_status(base):
    assert [p.id for p in base.pedidos.listar("C1", StatusPedido.ENTREGUE)] == ["P1"]
    assert [p.id for p in base.pedidos.listar("C1", StatusPedido.AGUARDANDO_ENTREGA)] == ["P2"]


def test_pedido_de_outro_cliente_e_indistinguivel_de_inexistente(base):
    assert base.pedidos.obter("P3", "C1") is None
    assert base.pedidos.obter("NAO-EXISTE", "C1") is None
    assert base.pedidos.obter("P1", "C1").origem_chamado_id == "R00001"


def test_rastreio_so_para_o_dono_e_em_ordem_cronologica(base):
    base.pedidos.salvar_rastreio([EventoRastreio(pedido_id="P1", data="2026-05-03", descricao="Em transporte"),
                                  EventoRastreio(pedido_id="P1", data="2026-05-01", descricao="Confirmado")])
    assert [e.descricao for e in base.pedidos.rastreio("P1", "C1")] == ["Confirmado", "Em transporte"]
    assert base.pedidos.rastreio("P1", "C2") == []


# ---------- atendimentos ----------
def test_criar_atendimento_persiste_protocolo_e_estado_inicial(base):
    a = base.atendimentos.criar("C1", "P1")
    assert a.id.startswith("QC-") and (a.status, a.versao, a.pedido_id) == (SA.ABERTO, 1, "P1")
    assert base.atendimentos.obter(a.id) == a


def test_protocolos_sao_unicos_mesmo_com_colisao_do_gerador(repos):
    ids = iter(["QC-X", "QC-X", "QC-X", "QC-Y"])
    repos.atendimentos.definir_gerador(lambda: next(ids))
    repos.clientes.salvar(Cliente(id="C1", nome="A"))
    a, b = repos.atendimentos.criar("C1", None), repos.atendimentos.criar("C1", None)
    assert (a.id, b.id) == ("QC-X", "QC-Y")


def test_atendimento_de_outro_cliente_nao_e_acessivel(base):
    a = base.atendimentos.criar("C1", "P1")
    assert base.atendimentos.obter_do_cliente(a.id, "C1") == a
    assert base.atendimentos.obter_do_cliente(a.id, "C2") is None
    assert base.atendimentos.listar_do_cliente("C2") == []
    assert [x.id for x in base.atendimentos.listar_do_cliente("C1")] == [a.id]


def test_salvar_com_versao_esperada_atualiza_e_versao_velha_conflita(base):
    a = base.atendimentos.criar("C1", "P1")
    b = a.transitar(SA.EM_PROCESSAMENTO)
    base.atendimentos.salvar(b, versao_esperada=a.versao)
    assert base.atendimentos.obter(a.id).status is SA.EM_PROCESSAMENTO
    with pytest.raises(ConflitoDeVersao):
        base.atendimentos.salvar(a.assumir("op"), versao_esperada=a.versao)
    assert base.atendimentos.obter(a.id).modo.value == "AUTOMATICO"    # a escrita velha nao vazou


def test_escritas_concorrentes_a_mesma_versao_so_uma_vence(base):
    a = base.atendimentos.criar("C1", "P1")
    resultados, barreira = [], threading.Barrier(8)

    def tenta(i):
        barreira.wait()
        try:
            base.atendimentos.salvar(a.assumir(f"op{i}"), versao_esperada=a.versao)
            resultados.append("ok")
        except ConflitoDeVersao:
            resultados.append("conflito")
    ts = [threading.Thread(target=tenta, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(resultados) == ["conflito"] * 7 + ["ok"]
    assert base.atendimentos.obter(a.id).versao == a.versao + 1


def test_mensagens_em_ordem_e_isoladas_por_atendimento(base):
    a, b = base.atendimentos.criar("C1", "P1"), base.atendimentos.criar("C2", "P3")
    m1 = base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="oi"))
    base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=b.id, autor=Autor.CLIENTE, texto="segredo de B"))
    base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto="ola"))
    assert m1.id is not None
    assert [(m.autor, m.texto) for m in base.atendimentos.mensagens(a.id)] == [(Autor.CLIENTE, "oi"), (Autor.ATENDIMENTO, "ola")]


def test_mensagem_em_atendimento_inexistente_e_erro(base):
    with pytest.raises(AtendimentoInexistente):
        base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id="QC-NAO", autor=Autor.CLIENTE, texto="oi"))


def test_acoes_do_operador_preservam_o_original(base):
    a = base.atendimentos.criar("C1", "P1")
    base.atendimentos.registrar_acao(AcaoOperador(
        atendimento_id=a.id, operador="op1", tipo=TipoAcao.EDITAR, justificativa="tom",
        original={"mensagem": "A"}, editado={"mensagem": "B"}))
    (acao,) = base.atendimentos.acoes(a.id)
    assert (acao.original, acao.editado, acao.operador) == ({"mensagem": "A"}, {"mensagem": "B"}, "op1")


def test_listagem_do_operador_filtra_por_status_e_busca(base):
    a, b = base.atendimentos.criar("C1", "P1"), base.atendimentos.criar("C2", "P3")
    base.atendimentos.salvar(b.transitar(SA.EM_PROCESSAMENTO).transitar(SA.AGUARDANDO_OPERADOR), b.versao)
    assert {x.id for x in base.atendimentos.listar()} == {a.id, b.id}
    assert [x.id for x in base.atendimentos.listar(status=SA.AGUARDANDO_OPERADOR)] == [b.id]
    assert [x.id for x in base.atendimentos.listar(busca=a.id[-6:])] == [a.id]
    assert base.atendimentos.listar(busca="nao-existe") == []


# ---------- fase 2 / M4: meta da mensagem e propostas retidas ----------
def test_mensagem_preserva_meta_estruturada(base):
    a = base.atendimentos.criar("C1", "P1")
    meta = {"desfecho": "instrucoes", "proximos_passos": ["Envie a foto"], "avisos": []}
    base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto="x", meta=meta))
    base.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="y"))
    ms = base.atendimentos.mensagens(a.id)
    assert ms[0].meta == meta and ms[1].meta is None


def test_proposta_pendente_e_a_ultima_e_resolver_a_tira_da_fila(base):
    from src.domain.atendimento import EstadoProposta, Proposta
    a = base.atendimentos.criar("C1", "P1")
    assert base.atendimentos.proposta_pendente(a.id) is None
    p1 = base.atendimentos.salvar_proposta(Proposta(atendimento_id=a.id, execucao="e1", conteudo={"mensagem": "A"}))
    p2 = base.atendimentos.salvar_proposta(Proposta(atendimento_id=a.id, execucao="e2", conteudo={"mensagem": "B"}))
    assert p1.id and p2.id and p2.id > p1.id
    assert base.atendimentos.proposta_pendente(a.id).conteudo == {"mensagem": "B"}
    base.atendimentos.resolver_proposta(p2.id, EstadoProposta.APROVADA)
    assert base.atendimentos.proposta_pendente(a.id).conteudo == {"mensagem": "A"}


def test_salvar_rastreio_de_novo_nao_duplica(base):
    eventos = [EventoRastreio(pedido_id="P1", data="2026-05-01", descricao="Confirmado")]
    base.pedidos.salvar_rastreio(eventos)
    base.pedidos.salvar_rastreio(eventos)
    assert len(base.pedidos.rastreio("P1", "C1")) == 1


def test_salvar_cliente_e_pedido_existentes_atualiza_sem_apagar_atendimentos(base):
    a = base.atendimentos.criar("C1", "P1")
    base.clientes.salvar(Cliente(id="C1", nome="Outro nome"))
    base.pedidos.salvar(pedido("P1", "C1", "2026-05-01", StatusPedido.AGUARDANDO_ENTREGA))
    assert base.clientes.obter("C1").nome == "Outro nome"
    assert base.pedidos.obter("P1", "C1").status is StatusPedido.AGUARDANDO_ENTREGA
    assert base.atendimentos.obter(a.id) == a


def test_busca_trata_curinga_como_texto(base):
    a = base.atendimentos.criar("C1", "P1")
    assert base.atendimentos.listar(busca="%") == [] and base.atendimentos.listar(busca="_") == []
    assert [x.id for x in base.atendimentos.listar(busca=a.id.upper())] == [a.id]


def test_proposta_em_atendimento_inexistente_e_erro(base):
    from src.domain.atendimento import Proposta
    with pytest.raises(AtendimentoInexistente):
        base.atendimentos.salvar_proposta(Proposta(atendimento_id="QC-NAO", execucao="e", conteudo={}))
