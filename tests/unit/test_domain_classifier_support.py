from src.domain.area import Area
from src.domain.models import Ticket
from src.domain.routing import AreaChoice, RoutingDecision
from src.domain.state import project_for_classifier


def test_escolha_pode_sinalizar_escalada_e_por_padrao_nao_sinaliza():
    assert AreaChoice(area=Area.ENTREGA, confianca=0.9, justificativa="j").precisa_escalar is False
    c = AreaChoice(area=Area.ENTREGA, confianca=0.4, justificativa="j", precisa_escalar=True)
    assert RoutingDecision(escolhas=[c]).precisa_escalar is True


def test_projecao_do_classificador_so_leva_texto_e_produto():
    t = Ticket(id="T1", texto="chegou quebrado", produto="Mouse", tipo_cliente="premium",
               vendedor="Loja", tipo_vendedor="vendedor", categoria_informada="entrega")
    assert project_for_classifier(t) == {"texto": "chegou quebrado", "produto": "Mouse"}
