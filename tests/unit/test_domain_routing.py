import pytest
from pydantic import ValidationError

from src.domain.area import Area
from src.domain.models import Ticket
from src.domain.routing import AreaChoice, RoutingDecision


def test_ticket_exige_id_e_texto_nao_vazios():
    with pytest.raises(ValidationError):
        Ticket(id="", texto="x")
    with pytest.raises(ValidationError):
        Ticket(id="T1", texto="   ")


def test_roteamento_com_uma_area():
    r = RoutingDecision(escolhas=[AreaChoice(area=Area.ENTREGA, confianca=0.9, justificativa="atraso")])
    assert r.areas == [Area.ENTREGA] and not r.multiarea and not r.sem_rota


def test_roteamento_multiarea_quando_duas_areas_distintas():
    r = RoutingDecision(escolhas=[
        AreaChoice(area=Area.ENTREGA, confianca=0.8, justificativa="a"),
        AreaChoice(area=Area.DEFEITO, confianca=0.7, justificativa="b")])
    assert r.multiarea


def test_sem_tool_exige_esclarecimento_do_modelo_e_nao_inventa_area():
    r = RoutingDecision(escolhas=[], mensagem_modelo="Qual produto?")
    assert r.sem_rota and r.areas == []
    with pytest.raises(ValidationError):
        RoutingDecision(escolhas=[])  # sem rota e sem explicacao => proibido esconder


def test_confianca_baixa_e_explicita():
    r = RoutingDecision(escolhas=[AreaChoice(area=Area.DEFEITO, confianca=0.3, justificativa="?")])
    assert r.baixa_confianca(limiar=0.5)
    assert not r.baixa_confianca(limiar=0.2)


def test_area_duplicada_e_rejeitada():
    with pytest.raises(ValidationError):
        RoutingDecision(escolhas=[
            AreaChoice(area=Area.ENTREGA, confianca=0.8, justificativa="a"),
            AreaChoice(area=Area.ENTREGA, confianca=0.7, justificativa="b")])
