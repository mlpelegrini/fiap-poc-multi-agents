"""Eventos em tempo real publicados pelo EnviarMensagem: digitando, mensagens, status e proposta (so operador)."""
from src.application.agente_atendimento import ResultadoTurno
from src.application.enviar_mensagem import EnviarMensagem
from src.domain.atendimento import Autor, Cliente, Mensagem, Pedido, StatusPedido
from tests.fakes.eventos import EventosFake
from tests.fakes.repositorios import criar_repositorios_fake
from tests.fakes.trace import InMemoryTrace
from tests.unit.test_enviar_mensagem import AgenteFake

CLIENTE_TIPOS = {"mensagem", "status", "digitando"}


def montar(agente):
    r = criar_repositorios_fake()
    r.clientes.salvar(Cliente(id="C1", nome="Ana"))
    r.pedidos.salvar(Pedido(id="P1", cliente_id="C1", produto="Mouse", valor_centavos=1000, data_compra="2026-05-01",
                            status=StatusPedido.ENTREGUE))
    a = r.atendimentos.criar("C1", "P1")
    bus = EventosFake()
    return EnviarMensagem(r.clientes, r.pedidos, r.atendimentos, agente, InMemoryTrace(), eventos=bus), a, bus, r


def sequencia(bus, tipos=None):
    return [(e.tipo, e.dados["digitando"] if e.tipo == "digitando" else e.dados.get("status") or e.dados.get("autor")) for e in bus.desde(0, tipos=tipos)]


def test_turno_normal_publica_digitando_mensagens_e_status_na_ordem():
    uc, a, bus, _ = montar(AgenteFake())
    uc.executar("C1", a.id, "Oi")
    assert sequencia(bus) == [("status", "EM_PROCESSAMENTO"), ("mensagem", "CLIENTE"), ("digitando", True),
                              ("mensagem", "ATENDIMENTO"), ("status", "RESPONDIDO"), ("digitando", False)]


def test_todos_os_eventos_do_atendimento_levam_o_protocolo():
    uc, a, bus, _ = montar(AgenteFake())
    uc.executar("C1", a.id, "Oi")
    assert {e.atendimento_id for e in bus.desde(0)} == {a.id}


def test_eventos_para_o_cliente_nao_carregam_dados_internos():
    uc, a, bus, _ = montar(AgenteFake(ResultadoTurno(proposta={"motivos": ["multiarea"], "resposta": {"mensagem": "SEGREDO"}},
                                                     motivos_pausa=["multiarea"])))
    uc.executar("C1", a.id, "Oi")
    for e in bus.desde(0, tipos=CLIENTE_TIPOS):
        assert "SEGREDO" not in str(e.dados) and "multiarea" not in str(e.dados)
        assert set(e.dados) <= {"status", "digitando", "autor", "mensagem_id"}


def test_pausa_publica_status_e_proposta_so_para_o_operador():
    uc, a, bus, _ = montar(AgenteFake(ResultadoTurno(proposta={"motivos": ["multiarea"]}, motivos_pausa=["multiarea"])))
    uc.executar("C1", a.id, "Oi")
    assert ("status", "AGUARDANDO_OPERADOR") in sequencia(bus, CLIENTE_TIPOS)
    assert not any(t == "proposta" for t, _ in sequencia(bus, CLIENTE_TIPOS))
    (p,) = [e for e in bus.desde(0) if e.tipo == "proposta"]
    assert p.dados["motivos"] == ["multiarea"]


def test_falha_do_agente_encerra_o_digitando_e_publica_proposta_com_o_motivo():
    def quebra(ctx):
        raise RuntimeError("bug")
    uc, a, bus, _ = montar(AgenteFake(acao=quebra))
    uc.executar("C1", a.id, "Oi")
    seq = sequencia(bus)
    assert seq[-1] == ("digitando", False) and ("status", "AGUARDANDO_OPERADOR") in seq
    assert [e.dados["motivos"] for e in bus.desde(0) if e.tipo == "proposta"] == [["falha_no_atendimento"]]


def test_mensagem_retida_para_o_operador_publica_mensagem_do_cliente_e_status():
    uc, a, bus, r = montar(AgenteFake())
    r.atendimentos.salvar(a.assumir("op1"), a.versao)
    uc.executar("C1", a.id, "alguem?")
    assert [("mensagem", "CLIENTE"), ("status", "AGUARDANDO_OPERADOR")] == sequencia(bus)


def test_sem_barramento_o_caso_de_uso_continua_funcionando():
    r = criar_repositorios_fake()
    r.clientes.salvar(Cliente(id="C1", nome="Ana"))
    a = r.atendimentos.criar("C1", None)
    EnviarMensagem(r.clientes, r.pedidos, r.atendimentos, AgenteFake(), InMemoryTrace()).executar("C1", a.id, "Oi")
    assert r.atendimentos.obter(a.id).status.value == "RESPONDIDO"
