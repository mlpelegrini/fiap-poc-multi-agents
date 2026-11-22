import pytest

from src.domain.area import Area
from src.domain.models import Evidence, Ticket
from src.domain.parecer import Parecer
from src.domain.routing import AreaChoice, RoutingDecision
from src.domain.state import TicketState, project_for_agent, project_for_composer
from src.domain.status import TicketStatus as S
from tests.fakes.politicas import APLICADA, REGRA

T = Ticket(id="T1", texto="meu pedido nao chegou", produto="Mouse", tipo_cliente="premium",
           vendedor="Loja X", tipo_vendedor="vendedor", categoria_informada="entrega")


def parecer(status=S.AGUARDANDO_CLIENTE, area=Area.ENTREGA):
    ev = [Evidence(chunk_id="R9", linha_csv=5, score=0.7, texto="TRECHO CRU", classe="entrega")]
    return Parecer(area=area, conclusao="aguardar dados", status_sugerido=status, evidencias=ev, regras_aplicadas=[APLICADA])


def test_estado_nasce_em_analise_e_isolado_por_ticket():
    a, b = TicketState(ticket=T), TicketState(ticket=T.model_copy(update={"id": "T2"}))
    a.add_parecer(parecer())
    assert a.status is S.EM_ANALISE and b.pareceres == []


def test_finalizar_usa_status_consolidado_e_trava_o_estado():
    s = TicketState(ticket=T)
    s.set_routing(RoutingDecision(escolhas=[AreaChoice(area=Area.ENTREGA, confianca=0.9, justificativa="j")]))
    s.add_parecer(parecer(S.AGUARDANDO_CLIENTE))
    assert s.finalize() is S.AGUARDANDO_CLIENTE and s.status is S.AGUARDANDO_CLIENTE
    with pytest.raises(ValueError):
        s.add_parecer(parecer())  # estado final e imutavel


def test_sem_rota_finaliza_com_status_informado_explicitamente():
    s = TicketState(ticket=T)
    s.set_routing(RoutingDecision(escolhas=[], mensagem_modelo="qual produto?"))
    assert s.finalize(S.AGUARDANDO_CLIENTE) is S.AGUARDANDO_CLIENTE


def test_falha_registra_erro_e_finaliza_como_erro():
    s = TicketState(ticket=T)
    s.fail("timeout no LLM")
    assert s.status is S.ERRO and s.erros == ["timeout no LLM"]


def test_projecao_do_agente_so_tem_campos_necessarios():
    p = project_for_agent(T.model_copy(update={"tipo_cliente": None}), Area.ENTREGA)
    assert set(p) == {"texto", "produto", "vendedor"}


def test_dados_que_escolhem_a_regra_oficial_vao_a_toda_area_quando_existem():
    t = T.model_copy(update={"data_abertura": "2026-07-26", "valor_pago": "R$ 81,53",
                             "categoria_produto": "brinquedo", "tipo_cliente": "premium"})
    for area in Area:
        p = project_for_agent(t, area)
        assert {"data_abertura", "valor_pago", "categoria_produto", "tipo_cliente"} <= set(p)
        assert "categoria_informada" not in p
    assert "categoria_informada" not in project_for_agent(T, Area.DEVOLUCAO_RESSARCIMENTO)
    assert "tipo_cliente" in project_for_agent(T, Area.DEVOLUCAO_RESSARCIMENTO)


def test_projecao_do_compositor_nao_carrega_trechos_crus():
    c = project_for_composer(T, [parecer()], S.AGUARDANDO_CLIENTE)
    assert "TRECHO CRU" not in str(c)
    assert c["status"] == "AGUARDANDO_CLIENTE"
    assert "fontes" not in c["pareceres"][0] and "R9" not in str(c)  # ids ficam so no trace/auditoria
    assert c["pareceres"][0]["n_casos_consultados"] == 1
