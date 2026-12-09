"""Caso de uso EnviarMensagem: transicoes, pausa, falhas e concorrencia (agente falso; repositorios fake)."""
import threading
import time

import pytest

from src.application.agente_atendimento import AgenteFalhou, ResultadoTurno
from src.application.enviar_mensagem import EnviarMensagem
from src.domain.atendimento import Autor, Cliente, EstadoProposta, Mensagem, Modo, Pedido, StatusPedido, TransicaoInvalida
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import AtendimentoNaoEncontrado, AtendimentoOcupado
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace


class AgenteFake:
    """Dobre do Agente de Atendimento (so em tests/): devolve o resultado combinado e guarda os contextos."""

    def __init__(self, resultado=None, acao=None, demora=0.0, reanalise=None):
        self.resultado, self.acao, self.demora, self.contextos = resultado, acao, demora, []
        self.reanalise, self.reanalises = reanalise, []       # reanalise: callable(ctx) -> ResultadoTurno (pode levantar)

    def reanalisar(self, ctx):
        self.reanalises.append(ctx)
        return self.reanalise(ctx)

    def turno(self, ctx):
        self.contextos.append(ctx)
        if self.demora:
            time.sleep(self.demora)
        if self.acao:
            return self.acao(ctx)
        return self.resultado or ResultadoTurno(
            mensagem=Mensagem(atendimento_id=ctx.atendimento.id, autor=Autor.ATENDIMENTO, texto="Ola! Como posso ajudar?"))


@pytest.fixture
def mundo():
    r = criar_repositorios_fake()
    for c in ("C1", "C2"):
        r.clientes.salvar(Cliente(id=c, nome=f"Cliente {c}"))
    r.pedidos.salvar(Pedido(id="P1", cliente_id="C1", produto="Mouse", valor_centavos=1000, data_compra="2026-05-01",
                            status=StatusPedido.ENTREGUE))
    a = r.atendimentos.criar("C1", "P1")
    return r, a, InMemoryTrace()


def uc(r, agente, trace):
    return EnviarMensagem(r.clientes, r.pedidos, r.atendimentos, agente, trace)


# ---------- caminho normal ----------
def test_mensagem_normal_guarda_cliente_e_atendimento_e_termina_respondido(mundo):
    r, a, trace = mundo
    res = uc(r, AgenteFake(), trace).executar("C1", a.id, "Oi, preciso de ajuda", atalho="Produto com defeito")
    assert res.atendimento.status is SA.RESPONDIDO and not res.pausado
    ms = r.atendimentos.mensagens(a.id)
    assert [(m.autor, m.texto) for m in ms] == [(Autor.CLIENTE, "Oi, preciso de ajuda"),
                                                (Autor.ATENDIMENTO, "Ola! Como posso ajudar?")]
    assert r.atendimentos.obter(a.id).status is SA.RESPONDIDO


def test_trace_registra_mensagem_do_cliente_com_atalho_como_entrada_e_conclusao_do_turno(mundo):
    r, a, trace = mundo
    uc(r, AgenteFake(), trace).executar("C1", a.id, "Oi", atalho="Onde esta meu pedido?")
    ev = trace.read(a.id)
    msg = next(e for e in ev if e.etapa == "mensagem_cliente")
    assert msg.entrada_projetada == {"texto": "Oi", "atalho": "Onde esta meu pedido?"} and msg.agente == "cliente"
    fim = next(e for e in ev if e.etapa == "turno_concluido")
    assert fim.status == "RESPONDIDO" and fim.execucao == msg.execucao


def test_agente_recebe_so_o_historico_do_proprio_atendimento(mundo):
    r, a, trace = mundo
    b = r.atendimentos.criar("C1", "P1")
    ag = AgenteFake()
    uc(r, ag, trace).executar("C1", a.id, "segredo do atendimento A", None)
    uc(r, ag, trace).executar("C1", b.id, "ola em B", None)
    assert all("segredo" not in m.texto for m in ag.contextos[1].mensagens)
    assert ag.contextos[1].atendimento.id == b.id and ag.contextos[1].pedido.id == "P1"


# ---------- autorizacao e estados ----------
def test_cliente_nao_envia_mensagem_em_atendimento_alheio(mundo):
    r, a, trace = mundo
    with pytest.raises(AtendimentoNaoEncontrado):
        uc(r, AgenteFake(), trace).executar("C2", a.id, "oi", None)
    assert r.atendimentos.mensagens(a.id) == [] and trace.all == []


def test_atendimento_encerrado_recusa_mensagem_sem_gravar_nada(mundo):
    r, a, trace = mundo
    r.atendimentos.salvar(a.transitar(SA.ENCERRADO), a.versao)
    with pytest.raises(TransicaoInvalida):
        uc(r, AgenteFake(), trace).executar("C1", a.id, "oi", None)
    assert r.atendimentos.mensagens(a.id) == []


def test_mensagem_vazia_e_recusada_antes_de_mudar_o_estado(mundo):
    r, a, trace = mundo
    with pytest.raises(ValueError):
        uc(r, AgenteFake(), trace).executar("C1", a.id, "   ", None)
    assert r.atendimentos.obter(a.id).status is SA.ABERTO and r.atendimentos.obter(a.id).versao == a.versao


# ---------- pausa (HITL) ----------
def test_resposta_retida_pausa_o_atendimento_e_nao_chega_ao_cliente(mundo):
    r, a, trace = mundo
    proposta = {"resposta": {"mensagem": "Vamos escalar."}, "motivos": ["status_escalado_humano"]}
    ag = AgenteFake(ResultadoTurno(proposta=proposta, motivos_pausa=["status_escalado_humano"]))
    res = uc(r, ag, trace).executar("C1", a.id, "Meu produto quebrou", None)
    assert res.pausado and res.motivos == ["status_escalado_humano"]
    assert r.atendimentos.obter(a.id).status is SA.AGUARDANDO_OPERADOR
    assert [m.autor for m in r.atendimentos.mensagens(a.id)] == [Autor.CLIENTE]       # nenhuma resposta substituta
    p = r.atendimentos.proposta_pendente(a.id)
    assert p.conteudo == proposta and p.estado is EstadoProposta.PENDENTE


def test_erro_do_fluxo_entrega_a_mensagem_e_tambem_deixa_proposta_para_o_operador(mundo):
    r, a, trace = mundo
    ag = AgenteFake(ResultadoTurno(
        mensagem=Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto="Falha no atendimento automatico."),
        proposta={"motivos": ["status_erro"]}, motivos_pausa=["status_erro"]))
    uc(r, ag, trace).executar("C1", a.id, "oi", None)
    assert [m.autor for m in r.atendimentos.mensagens(a.id)] == [Autor.CLIENTE, Autor.ATENDIMENTO]
    assert r.atendimentos.obter(a.id).status is SA.AGUARDANDO_OPERADOR and r.atendimentos.proposta_pendente(a.id)


def test_enquanto_aguarda_operador_novas_mensagens_so_sao_guardadas(mundo):
    r, a, trace = mundo
    uc(r, AgenteFake(ResultadoTurno(proposta={"motivos": ["multiarea"]}, motivos_pausa=["multiarea"])), trace).executar("C1", a.id, "um", None)  # noqa: E501
    ag2 = AgenteFake()
    res = uc(r, ag2, trace).executar("C1", a.id, "mais um detalhe", None)
    assert ag2.contextos == [] and res.pausado
    assert [m.texto for m in r.atendimentos.mensagens(a.id)] == ["um", "mais um detalhe"]
    assert r.atendimentos.obter(a.id).status is SA.AGUARDANDO_OPERADOR


def test_com_o_operador_no_comando_o_agente_nao_responde(mundo):
    r, a, trace = mundo
    r.atendimentos.salvar(a.assumir("op1"), a.versao)
    ag = AgenteFake()
    res = uc(r, ag, trace).executar("C1", a.id, "alguem ai?", None)
    cur = r.atendimentos.obter(a.id)
    assert ag.contextos == [] and res.pausado and cur.status is SA.AGUARDANDO_OPERADOR and cur.modo is Modo.OPERADOR


# ---------- falhas ----------
def test_falha_do_agente_pausa_com_motivo_explicito_e_guarda_a_mensagem_do_cliente(mundo):
    r, a, trace = mundo

    def quebra(ctx):
        raise AgenteFalhou("falha ao consultar o modelo: fora do ar")
    res = uc(r, AgenteFake(acao=quebra), trace).executar("C1", a.id, "oi", None)
    assert res.pausado and res.motivos == ["falha_no_atendimento"] and "fora do ar" in res.erro
    assert r.atendimentos.obter(a.id).status is SA.AGUARDANDO_OPERADOR
    assert [m.autor for m in r.atendimentos.mensagens(a.id)] == [Autor.CLIENTE]
    p = r.atendimentos.proposta_pendente(a.id)
    assert p.conteudo["motivos"] == ["falha_no_atendimento"] and "fora do ar" in p.conteudo["erro"]
    assert any(e.erros for e in trace.read(a.id) if e.etapa == "turno_concluido")


def test_erro_inesperado_tambem_e_registrado_nunca_engolido(mundo):
    r, a, trace = mundo

    def bug(ctx):
        raise RuntimeError("bug interno")
    res = uc(r, AgenteFake(acao=bug), trace).executar("C1", a.id, "oi", None)
    assert res.pausado and "bug interno" in res.erro and "RuntimeError" in res.erro


# ---------- concorrencia ----------
def test_varias_mensagens_simultaneas_so_uma_roda_e_as_outras_recebem_ocupado(mundo):
    r, a, trace = mundo
    ag = AgenteFake(demora=0.15)
    casos, barreira = [], threading.Barrier(6)

    def envia(i):
        barreira.wait()
        try:
            uc(r, ag, trace).executar("C1", a.id, f"msg {i}", None)
            casos.append("ok")
        except AtendimentoOcupado:
            casos.append("ocupado")
    ts = [threading.Thread(target=envia, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(casos) == ["ocupado"] * 5 + ["ok"] and len(ag.contextos) == 1
    assert len([m for m in r.atendimentos.mensagens(a.id) if m.autor is Autor.CLIENTE]) == 1   # perdedores nao gravam


def test_mensagem_durante_o_processamento_recebe_ocupado(mundo):
    r, a, trace = mundo
    dentro, solta = threading.Event(), threading.Event()

    def segura(ctx):
        dentro.set()
        solta.wait(5)
        return ResultadoTurno(mensagem=Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto="ok"))
    t = threading.Thread(target=lambda: uc(r, AgenteFake(acao=segura), trace).executar("C1", a.id, "primeira", None))
    t.start()
    assert dentro.wait(5)
    with pytest.raises(AtendimentoOcupado):
        uc(r, AgenteFake(), trace).executar("C1", a.id, "segunda", None)
    solta.set()
    t.join()
    assert r.atendimentos.obter(a.id).status is SA.RESPONDIDO


def test_operador_assume_durante_o_processamento_e_a_resposta_fica_retida(mundo):
    r, a, trace = mundo

    def operador_assume_no_meio(ctx):
        cur = r.atendimentos.obter(a.id)
        r.atendimentos.salvar(cur.assumir("op1"), cur.versao)
        return ResultadoTurno(mensagem=Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto="resposta do agente"))
    res = uc(r, AgenteFake(acao=operador_assume_no_meio), trace).executar("C1", a.id, "oi", None)
    cur = r.atendimentos.obter(a.id)
    assert res.pausado and "concorrencia" in res.motivos
    assert cur.modo is Modo.OPERADOR and cur.status is SA.AGUARDANDO_OPERADOR
    assert [m.autor for m in r.atendimentos.mensagens(a.id)] == [Autor.CLIENTE]          # nada foi ao cliente
    assert r.atendimentos.proposta_pendente(a.id).conteudo["resposta_do_agente"]["texto"] == "resposta do agente"
    assert any(e.etapa == "resultado_retido_por_concorrencia" for e in trace.read(a.id))
