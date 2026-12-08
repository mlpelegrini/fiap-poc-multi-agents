"""HITL completo: aprovar, editar (original preservado), rejeitar com orientacao (reexecuta o fluxo), assumir, responder,
devolver e encerrar. Toda acao: justificativa obrigatoria, CAS por versao, trace com autor/horario/justificativa."""
import threading

import pytest

from src.application.acoes_operador import AcoesDoOperador, resposta_aprovavel
from src.application.agente_atendimento import AgenteFalhou, ResultadoTurno
from src.application.atendimento_casos import ReabrirAtendimento
from src.domain.atendimento import Autor, Cliente, EstadoProposta, Mensagem, Modo, Pedido, Proposta, StatusPedido, TipoAcao
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import AcaoNaoPermitida, AtendimentoNaoEncontrado, ConflitoDeVersao, SemPropostaPendente
from tests.fakes.eventos import EventosFake
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace
from tests.unit.test_enviar_mensagem import AgenteFake

RESPOSTA = {"status": "AGUARDANDO_CLIENTE", "desfecho": "INSTRUCOES", "mensagem": "Precisamos de uma foto do defeito.",
            "proximos_passos": ["Envie uma foto"], "avisos": ["Base sem politica oficial", "Divergencia entre pedido e relato"],
            "fontes": ["R00001"]}
PROPOSTA = {"resposta": RESPOSTA, "status": "AGUARDANDO_CLIENTE", "areas": ["defeito", "entrega"],
            "motivos": ["multiarea", "lacuna_conflitante"], "execucao_do_fluxo": "fx1"}


class Mundo:
    def __init__(self, reanalise=None):
        r = self.r = criar_repositorios_fake()
        r.clientes.salvar(Cliente(id="C1", nome="Ana"))
        r.pedidos.salvar(Pedido(id="P1", cliente_id="C1", produto="Mouse", valor_centavos=1000, data_compra="2026-05-01",
                                status=StatusPedido.ENTREGUE))
        self.trace, self.bus = InMemoryTrace(), EventosFake()
        self.agente = AgenteFake(reanalise=reanalise or self._reanalise_padrao)
        self.acoes = AcoesDoOperador(r.clientes, r.pedidos, r.atendimentos, self.agente, self.trace, self.bus)

    @staticmethod
    def _reanalise_padrao(ctx):
        nova = {**PROPOSTA, "resposta": {**RESPOSTA, "mensagem": "Texto reanalisado."}, "motivos": ["reanalise_pedida_pelo_operador"],  # noqa: E501
                "reanalise": True}
        return ResultadoTurno(proposta=nova, motivos_pausa=nova["motivos"])

    def pausado(self, conteudo=None, status=SA.AGUARDANDO_OPERADOR):
        a = self.r.atendimentos.criar("C1", "P1")
        self.r.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto="Meu mouse chegou com defeito"))  # noqa: E501
        for s in (SA.EM_PROCESSAMENTO, status):
            n = a.transitar(s)
            self.r.atendimentos.salvar(n, a.versao)
            a = n
        self.r.atendimentos.salvar_proposta(Proposta(atendimento_id=a.id, execucao="t1", conteudo=conteudo or PROPOSTA))
        return a

    def atual(self, aid):
        return self.r.atendimentos.obter(aid)

    def msgs(self, aid):
        return self.r.atendimentos.mensagens(aid)

    def tipos_evento(self, aid):
        return [e.tipo for e in self.bus.desde(0, aid)]


@pytest.fixture
def m():
    return Mundo()


# ---------- aprovar ----------
def test_aprovar_entrega_a_resposta_do_fluxo_sem_alterar_e_registra_tudo(m):
    a = m.pausado()
    r = m.acoes.aprovar("maria", a.id, "Resposta coerente com o relato")
    assert r.status is SA.RESPONDIDO and m.atual(a.id).status is SA.RESPONDIDO
    msg = m.msgs(a.id)[-1]
    assert msg.autor is Autor.ATENDIMENTO and msg.texto == RESPOSTA["mensagem"]
    assert msg.meta["desfecho"] == "INSTRUCOES" and msg.meta["avisos"] == RESPOSTA["avisos"]      # lacunas preservadas
    assert msg.meta["proximos_passos"] == RESPOSTA["proximos_passos"]
    assert m.r.atendimentos.proposta_pendente(a.id) is None
    (acao,) = m.r.atendimentos.acoes(a.id)
    assert (acao.tipo, acao.operador, acao.justificativa) == (TipoAcao.APROVAR, "maria", "Resposta coerente com o relato")
    assert {"mensagem", "status", "proposta"} <= set(m.tipos_evento(a.id))


def test_aprovar_sem_justificativa_ou_fora_do_estado_nao_grava_nada(m):
    a = m.pausado()
    with pytest.raises(AcaoNaoPermitida, match="justificativa"):
        m.acoes.aprovar("maria", a.id, "   ")
    assert m.atual(a.id).status is SA.AGUARDANDO_OPERADOR and len(m.msgs(a.id)) == 1 and not m.r.atendimentos.acoes(a.id)
    ok = m.pausado(status=SA.RESPONDIDO)
    with pytest.raises(AcaoNaoPermitida, match="AGUARDANDO_OPERADOR"):
        m.acoes.aprovar("maria", ok.id, "x")


def test_aprovar_sem_proposta_pendente_e_erro(m):
    a = m.r.atendimentos.criar("C1", "P1")
    for s in (SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR):
        n = a.transitar(s); m.r.atendimentos.salvar(n, a.versao); a = n  # noqa: E702
    with pytest.raises(SemPropostaPendente):
        m.acoes.aprovar("maria", a.id, "x")


def test_proposta_de_erro_ou_sem_resposta_nao_e_aprovavel(m):
    erro = m.pausado({**PROPOSTA, "status": "ERRO", "motivos": ["status_erro"]})
    with pytest.raises(AcaoNaoPermitida, match="aprov"):
        m.acoes.aprovar("maria", erro.id, "x")
    with pytest.raises(AcaoNaoPermitida, match="aprov"):
        m.acoes.editar("maria", erro.id, "x", "texto novo")
    falha = m.pausado({"erro": "LLM fora do ar", "motivos": ["falha_no_atendimento"]})
    with pytest.raises(AcaoNaoPermitida):
        m.acoes.aprovar("maria", falha.id, "x")
    assert resposta_aprovavel(m.r.atendimentos.proposta_pendente(falha.id)) is None


def test_resposta_retida_por_concorrencia_tambem_pode_ser_aprovada(m):
    a = m.pausado({"motivos": ["concorrencia"], "resposta_do_agente": {"texto": "Qual item voce comprou?", "meta": None}})
    m.acoes.aprovar("maria", a.id, "ok")
    assert m.msgs(a.id)[-1].texto == "Qual item voce comprou?"


# ---------- editar ----------
def test_editar_preserva_o_original_nao_apaga_lacunas_e_assina_como_operador(m):
    a = m.pausado()
    m.acoes.editar("maria", a.id, "Texto mais claro", "Precisamos de uma foto nitida do defeito, por favor.")
    msg = m.msgs(a.id)[-1]
    assert msg.autor is Autor.OPERADOR and msg.texto == "Precisamos de uma foto nitida do defeito, por favor."
    assert msg.meta["avisos"] == RESPOSTA["avisos"] and msg.meta["mensagem_do_fluxo"] == RESPOSTA["mensagem"]
    (acao,) = m.r.atendimentos.acoes(a.id)
    assert acao.tipo is TipoAcao.EDITAR and acao.original["mensagem"] == RESPOSTA["mensagem"]
    assert acao.original["avisos"] == RESPOSTA["avisos"] and acao.editado["mensagem"] == msg.texto
    (ev,) = [e for e in m.trace.read(a.id) if e.etapa == "acao_operador"]
    assert ev.decisao["original"]["mensagem"] == RESPOSTA["mensagem"] and ev.decisao["editado"]["mensagem"] == msg.texto
    p = [p for p in m.r.atendimentos._props if p.atendimento_id == a.id][0]
    assert p.estado is EstadoProposta.EDITADA and p.conteudo == PROPOSTA          # proposta original intacta


def test_editar_exige_texto(m):
    a = m.pausado()
    for ruim in ("", "   ", "x" * 4001):
        with pytest.raises(AcaoNaoPermitida):
            m.acoes.editar("maria", a.id, "j", ruim)
    assert m.atual(a.id).status is SA.AGUARDANDO_OPERADOR


# ---------- rejeitar ----------
def test_rejeitar_reexecuta_o_fluxo_com_a_orientacao_e_devolve_nova_proposta_ao_operador(m):
    a = m.pausado()
    vistos = {}

    def reanalise(ctx):
        vistos["status_durante"] = m.atual(a.id).status
        vistos["ctx"] = ctx
        return Mundo._reanalise_padrao(ctx)
    m.agente.reanalise = reanalise
    r = m.acoes.rejeitar("maria", a.id, "Faltou considerar o prazo", "Considere que o produto foi entregue ha 40 dias")
    assert vistos["status_durante"] is SA.EM_PROCESSAMENTO                           # turno reservado durante a reanalise
    assert vistos["ctx"].orientacao_operador == "Considere que o produto foi entregue ha 40 dias"
    assert [x.texto for x in vistos["ctx"].mensagens] == ["Meu mouse chegou com defeito"]
    assert r.status is SA.AGUARDANDO_OPERADOR and len(m.msgs(a.id)) == 1               # nada foi ao cliente
    nova = m.r.atendimentos.proposta_pendente(a.id)
    assert nova.conteudo["resposta"]["mensagem"] == "Texto reanalisado." and nova.conteudo["reanalise"] is True
    estados = [p.estado for p in m.r.atendimentos._props if p.atendimento_id == a.id]
    assert estados == [EstadoProposta.REJEITADA, EstadoProposta.PENDENTE]
    (acao,) = m.r.atendimentos.acoes(a.id)
    assert acao.tipo is TipoAcao.REJEITAR and acao.orientacao == "Considere que o produto foi entregue ha 40 dias"


def test_rejeitar_sem_orientacao_ou_sem_justificativa_nao_faz_nada(m):
    a = m.pausado()
    with pytest.raises(AcaoNaoPermitida):
        m.acoes.rejeitar("maria", a.id, "j", "  ")
    with pytest.raises(AcaoNaoPermitida):
        m.acoes.rejeitar("maria", a.id, "", "oriente")
    assert not m.agente.reanalises and m.atual(a.id).status is SA.AGUARDANDO_OPERADOR
    assert m.r.atendimentos.proposta_pendente(a.id) is not None


def test_falha_na_reanalise_nao_deixa_o_atendimento_preso_e_fica_registrada(m):
    a = m.pausado()

    def quebra(ctx):
        raise AgenteFalhou("LLM fora do ar")
    m.agente.reanalise = quebra
    r = m.acoes.rejeitar("maria", a.id, "j", "tente de novo")
    assert r.status is SA.AGUARDANDO_OPERADOR
    nova = m.r.atendimentos.proposta_pendente(a.id)
    assert "LLM fora do ar" in nova.conteudo["erro"] and "falha_na_reanalise" in nova.conteudo["motivos"]
    assert [x for x in m.trace.read(a.id) if x.etapa == "turno_concluido" and x.erros]


# ---------- assumir / responder / devolver ----------
def test_assumir_responder_devolver_fluxo_manual(m):
    a = m.pausado()
    m.acoes.assumir("maria", a.id, "Vou ligar para o cliente")
    cur = m.atual(a.id)
    assert cur.modo is Modo.OPERADOR and cur.operador_id == "maria" and cur.status is SA.AGUARDANDO_OPERADOR
    with pytest.raises(AcaoNaoPermitida, match="assum"):
        m.acoes.assumir("joao", a.id, "tambem quero")
    with pytest.raises(AcaoNaoPermitida, match="devolver"):                       # ainda ha cliente esperando
        m.acoes.devolver("maria", a.id, "x")
    m.acoes.responder("maria", a.id, "Ola, aqui e a Maria. Pode enviar a foto?")
    msg = m.msgs(a.id)[-1]
    assert msg.autor is Autor.OPERADOR and msg.texto.startswith("Ola, aqui e a Maria")
    assert m.atual(a.id).status is SA.RESPONDIDO
    assert m.r.atendimentos.proposta_pendente(a.id) is None                          # a proposta foi substituida
    assert [p.estado for p in m.r.atendimentos._props] == [EstadoProposta.SUBSTITUIDA]
    m.acoes.devolver("maria", a.id, "Caso encaminhado")
    cur = m.atual(a.id)
    assert cur.modo is Modo.AUTOMATICO and cur.operador_id is None and cur.status is SA.RESPONDIDO
    assert [x.tipo for x in m.r.atendimentos.acoes(a.id)] == [TipoAcao.ASSUMIR, TipoAcao.RESPONDER, TipoAcao.DEVOLVER]


def test_so_quem_assumiu_responde_e_devolve(m):
    a = m.pausado()
    with pytest.raises(AcaoNaoPermitida, match="(?i)assum"):
        m.acoes.responder("maria", a.id, "oi")                                        # sem assumir
    m.acoes.assumir("maria", a.id, "j")
    for f in (lambda: m.acoes.responder("joao", a.id, "oi"), lambda: m.acoes.devolver("joao", a.id, "j")):
        with pytest.raises(AcaoNaoPermitida):
            f()


def test_responder_exige_texto_e_justificativa_padrao_honesta(m):
    a = m.pausado()
    m.acoes.assumir("maria", a.id, "j")
    with pytest.raises(AcaoNaoPermitida):
        m.acoes.responder("maria", a.id, "  ")
    m.acoes.responder("maria", a.id, "Mensagem do operador")
    assert m.r.atendimentos.acoes(a.id)[-1].justificativa == "Resposta manual ao cliente"


def test_apos_devolver_o_proximo_turno_volta_ao_agente(m):
    from src.application.enviar_mensagem import EnviarMensagem
    a = m.pausado(status=SA.RESPONDIDO)
    m.acoes.assumir("maria", a.id, "j")
    m.acoes.devolver("maria", a.id, "j")
    envio = EnviarMensagem(m.r.clientes, m.r.pedidos, m.r.atendimentos, m.agente, m.trace, m.bus)
    res = envio.executar("C1", a.id, "ainda sem resposta")
    assert not res.pausado and len(m.agente.contextos) == 1


def test_mensagem_do_cliente_com_operador_assumido_so_e_guardada(m):
    from src.application.enviar_mensagem import EnviarMensagem
    a = m.pausado(status=SA.RESPONDIDO)
    m.acoes.assumir("maria", a.id, "j")
    envio = EnviarMensagem(m.r.clientes, m.r.pedidos, m.r.atendimentos, m.agente, m.trace, m.bus)
    res = envio.executar("C1", a.id, "alguem ai?")
    assert res.pausado and not m.agente.contextos and m.atual(a.id).status is SA.AGUARDANDO_OPERADOR


# ---------- encerrar ----------
def test_encerrar_resolve_a_proposta_devolve_o_modo_e_o_cliente_pode_reabrir(m):
    a = m.pausado()
    m.acoes.assumir("maria", a.id, "j")
    r = m.acoes.encerrar("maria", a.id, "Resolvido por telefone")
    assert r.status is SA.ENCERRADO and r.modo is Modo.AUTOMATICO and r.operador_id is None
    assert m.r.atendimentos.proposta_pendente(a.id) is None
    with pytest.raises(AcaoNaoPermitida):
        m.acoes.encerrar("maria", a.id, "de novo")
    ReabrirAtendimento(m.r.atendimentos, m.trace).executar("C1", a.id)
    assert m.atual(a.id).status is SA.ABERTO


# ---------- transversais ----------
ACOES = [
    ("aprovar", lambda m, a: m.acoes.aprovar("maria", a.id, "ok"), "APROVAR"),
    ("editar", lambda m, a: m.acoes.editar("maria", a.id, "ok", "texto"), "EDITAR"),
    ("rejeitar", lambda m, a: m.acoes.rejeitar("maria", a.id, "ok", "oriente"), "REJEITAR"),
    ("assumir", lambda m, a: m.acoes.assumir("maria", a.id, "ok"), "ASSUMIR"),
    ("encerrar", lambda m, a: m.acoes.encerrar("maria", a.id, "ok"), "ENCERRAR"),
]


@pytest.mark.parametrize("nome,fazer,tipo", ACOES, ids=[x[0] for x in ACOES])
def test_toda_acao_vai_ao_trace_com_autor_justificativa_e_horario(m, nome, fazer, tipo):
    a = m.pausado()
    fazer(m, a)
    evs = [e for e in m.trace.read(a.id) if e.etapa == "acao_operador"]
    assert len(evs) == 1
    e = evs[0]
    assert e.agente == "operador:maria" and e.decisao["tipo"] == tipo and e.decisao["justificativa"] == "ok" and e.ts
    assert m.r.atendimentos.acoes(a.id)[-1].tipo.value == tipo


def test_atendimento_inexistente_e_erro_explicito(m):
    with pytest.raises(AtendimentoNaoEncontrado):
        m.acoes.assumir("maria", "QC-NAO-EXISTE", "x")


def test_duas_aprovacoes_simultaneas_so_uma_vence(m):
    a = m.pausado()
    barreira, erros, ok = threading.Barrier(2), [], []
    original = m.r.atendimentos.proposta_pendente

    def com_barreira(aid):
        p = original(aid)
        try:
            barreira.wait(timeout=2)
        except threading.BrokenBarrierError:
            pass
        return p
    m.r.atendimentos.proposta_pendente = com_barreira

    def tenta(op):
        try:
            m.acoes.aprovar(op, a.id, "ok")
            ok.append(op)
        except (ConflitoDeVersao, AcaoNaoPermitida) as e:
            erros.append(e)
    ts = [threading.Thread(target=tenta, args=(o,)) for o in ("maria", "joao")]
    [t.start() for t in ts]; [t.join() for t in ts]  # noqa: E702
    assert len(ok) == 1 and len(erros) == 1
    assert [x.autor for x in m.msgs(a.id)].count(Autor.ATENDIMENTO) == 1               # a resposta foi entregue uma vez so
