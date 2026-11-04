"""Casos de uso de leitura do operador: fila com filtros e detalhe completo (inclui o trace, que o cliente nunca ve)."""
import pytest

from src.application.operador import DetalharAtendimento, ListarFila
from src.domain.atendimento import (AcaoOperador, Autor, Cliente, Mensagem, Modo, Pedido, Proposta, StatusAtendimento as SA,
                                    StatusPedido, TipoAcao)
from src.domain.errors import AtendimentoNaoEncontrado
from src.ports.trace import TraceEvent
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace


@pytest.fixture
def ctx():
    r = criar_repositorios_fake()
    r.clientes.salvar(Cliente(id="C1", nome="Ana"))
    r.clientes.salvar(Cliente(id="C2", nome="Bruno"))
    r.pedidos.salvar(Pedido(id="P1", cliente_id="C1", produto="Mouse sem fio", valor_centavos=9990, data_compra="2026-05-01",
                            status=StatusPedido.ENTREGUE, origem_chamado_id="R00007"))
    r.pedidos.salvar(Pedido(id="P2", cliente_id="C2", produto="Monitor 27", valor_centavos=99900, data_compra="2026-04-01",
                            status=StatusPedido.AGUARDANDO_ENTREGA))
    return r, InMemoryTrace()


def mover(r, a, *status):
    for s in status:
        novo = a.transitar(s)
        r.atendimentos.salvar(novo, a.versao)
        a = novo
    return a


def ev(aid, agente, etapa, **kw):
    return TraceEvent(execucao="t1", ticket_id=aid, agente=agente, etapa=etapa, **kw)


def criar(r, cliente, pedido, *status):
    a = r.atendimentos.criar(cliente, pedido)
    r.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="ajuda"))
    return mover(r, a, *status)


def fila(ctx):
    r, tr = ctx
    return ListarFila(r.atendimentos, r.clientes, r.pedidos, tr)


def test_fila_mostra_todos_os_clientes_com_nome_pedido_e_contagem(ctx):
    r, _ = ctx
    a1 = criar(r, "C1", "P1")
    a2 = criar(r, "C2", "P2")
    linhas = {l.id: l for l in fila(ctx).executar()}
    assert set(linhas) == {a1.id, a2.id}
    assert linhas[a1.id].cliente_nome == "Ana" and linhas[a1.id].pedido_produto == "Mouse sem fio"
    assert linhas[a2.id].cliente_nome == "Bruno" and linhas[a1.id].total_mensagens == 1


def test_atendimento_sem_pedido_aparece_sem_produto(ctx):
    r, _ = ctx
    a = criar(r, "C1", None)
    (l,) = fila(ctx).executar()
    assert l.id == a.id and l.pedido_id is None and l.pedido_produto is None


def test_aguardando_operador_vem_primeiro_depois_o_mais_recente(ctx):
    r, _ = ctx
    antigo = criar(r, "C1", "P1")
    pausado = criar(r, "C2", "P2", SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR)
    recente = criar(r, "C1", None, SA.EM_PROCESSAMENTO, SA.RESPONDIDO)
    ids = [l.id for l in fila(ctx).executar()]
    assert ids[0] == pausado.id and set(ids[1:]) == {antigo.id, recente.id}


def test_filtros_por_status_modo_e_pendencia(ctx):
    r, _ = ctx
    a = criar(r, "C1", "P1", SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR)
    b = criar(r, "C2", "P2", SA.EM_PROCESSAMENTO, SA.RESPONDIDO)
    r.atendimentos.salvar(b.assumir("maria"), b.versao)
    f = fila(ctx)
    assert [l.id for l in f.executar(status=SA.AGUARDANDO_OPERADOR)] == [a.id]
    assert [l.id for l in f.executar(modo=Modo.OPERADOR)] == [b.id]
    assert [l.id for l in f.executar(so_pendentes=True)] == [a.id]


def test_pendente_tambem_quando_ha_proposta_pendente(ctx):
    r, _ = ctx
    a = criar(r, "C1", "P1", SA.EM_PROCESSAMENTO, SA.RESPONDIDO)
    r.atendimentos.salvar_proposta(Proposta(atendimento_id=a.id, execucao="t1", conteudo={"motivos": ["multiarea"]}))
    (l,) = fila(ctx).executar(so_pendentes=True)
    assert l.id == a.id and l.pendente


def test_busca_por_protocolo_cliente_ou_produto(ctx):
    r, _ = ctx
    a1, a2 = criar(r, "C1", "P1"), criar(r, "C2", "P2")
    f = fila(ctx)
    assert [l.id for l in f.executar(busca="ana")] == [a1.id]
    assert [l.id for l in f.executar(busca="monitor")] == [a2.id]
    assert [l.id for l in f.executar(busca=a2.id[-6:].lower())] == [a2.id]
    assert f.executar(busca="inexistente") == []


def test_areas_vem_do_trace_real_e_filtram(ctx):
    r, tr = ctx
    a1, a2 = criar(r, "C1", "P1"), criar(r, "C2", "P2")
    tr.record(ev(a1.id, "subagente:defeito", "subagente"))
    tr.record(ev(a1.id, "subagente:entrega", "subagente"))
    tr.record(ev(a2.id, "subagente:troca", "subagente"))
    tr.record(ev(a2.id, "classificador", "classificacao"))        # nao e subagente: nao conta como area
    f = fila(ctx)
    por_id = {l.id: l.areas for l in f.executar()}
    assert por_id[a1.id] == ["defeito", "entrega"] and por_id[a2.id] == ["troca"]
    assert [l.id for l in f.executar(area="entrega")] == [a1.id]
    assert f.executar(area="pagamento") == []


def test_detalhe_reune_conversa_proposta_acoes_trace_e_diagrama(ctx):
    r, tr = ctx
    a = criar(r, "C1", "P1", SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR)
    r.atendimentos.salvar_proposta(Proposta(atendimento_id=a.id, execucao="t1", conteudo={"motivos": ["multiarea"]}))
    r.atendimentos.registrar_acao(AcaoOperador(atendimento_id=a.id, operador="maria", tipo=TipoAcao.ASSUMIR,
                                               justificativa="vou ligar"))
    tr.record(ev(a.id, "cliente", "mensagem_cliente", entrada_projetada={"texto": "ajuda"}))
    d = DetalharAtendimento(r.atendimentos, r.clientes, r.pedidos, tr).executar(a.id)
    assert d.atendimento.id == a.id and d.cliente.nome == "Ana" and d.pedido.id == "P1"
    assert d.pedido.origem_chamado_id == "R00007"          # o operador ve o dado interno; o cliente nunca
    assert [m.texto for m in d.mensagens] == ["ajuda"]
    assert d.proposta.conteudo["motivos"] == ["multiarea"]
    assert [x.tipo for x in d.acoes] == [TipoAcao.ASSUMIR]
    assert [e.etapa for e in d.eventos] == ["mensagem_cliente"]
    assert d.diagrama.startswith("sequenceDiagram") and "Cliente->>Atend: mensagem" in d.diagrama


def test_detalhe_de_atendimento_inexistente_e_erro_explicito(ctx):
    r, tr = ctx
    with pytest.raises(AtendimentoNaoEncontrado):
        DetalharAtendimento(r.atendimentos, r.clientes, r.pedidos, tr).executar("QC-NAO-EXISTE")
