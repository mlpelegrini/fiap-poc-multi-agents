import pytest

from src.domain.area import Area
from src.domain.coherence import GAP_CLASSIFICACAO_INCERTA
from src.domain.models import Evidence, Gap, GapType, Ticket
from src.domain.parecer import Parecer
from src.domain.routing import AreaChoice, RoutingDecision
from src.domain.state import SEM_ROTA_STATUS, TicketState
from src.domain.status import TicketStatus as S
from tests.fakes.politicas import APLICADA, REGRA

T = Ticket(id="T1", texto="x")
EV = [Evidence(chunk_id="R1", linha_csv=2, score=0.7, texto="t", classe="entrega")]


def parecer(status, area=Area.ENTREGA):
    return Parecer(area=area, conclusao="c", status_sugerido=status, evidencias=EV, regras_aplicadas=[APLICADA],
                   acoes_cliente=["acao"] if status is S.AGUARDANDO_CLIENTE else [])


def rota(conf=0.9, escalar=False, area=Area.ENTREGA):
    return RoutingDecision(escolhas=[AreaChoice(area=area, confianca=conf, justificativa="j",
                                                precisa_escalar=escalar)])


def estado(status, **rota_kw):
    s = TicketState(ticket=T)
    s.set_routing(rota(**rota_kw))
    s.add_parecer(parecer(status))
    return s


def test_sem_sinais_o_status_proposto_e_o_consolidado_dos_pareceres():
    assert estado(S.RESOLVIDO).proposed_status() is S.RESOLVIDO


@pytest.mark.parametrize("base,esperado", [
    (S.RESOLVIDO, S.ESCALADO_HUMANO), (S.AGUARDANDO_CLIENTE, S.ESCALADO_HUMANO),
    (S.IMPOSSIVEL, S.ESCALADO_HUMANO), (S.ERRO, S.ERRO)])
def test_escalada_pedida_pelo_modelo_prevalece_exceto_sobre_erro(base, esperado):
    assert estado(base, escalar=True).proposed_status() is esperado


def test_baixa_confianca_impede_resolvido_mas_nao_rebaixa_outros_status():
    assert estado(S.RESOLVIDO, conf=0.2).proposed_status() is S.AGUARDANDO_CLIENTE
    assert estado(S.IMPOSSIVEL, conf=0.2).proposed_status() is S.IMPOSSIVEL
    assert estado(S.RESOLVIDO, conf=0.9).proposed_status() is S.RESOLVIDO


def test_lacuna_de_classificacao_incerta_so_existe_quando_ha_baixa_confianca():
    assert GAP_CLASSIFICACAO_INCERTA.tipo is GapType.INCOMPLETO
    assert estado(S.RESOLVIDO, conf=0.2).gaps_roteamento() == [GAP_CLASSIFICACAO_INCERTA]
    assert estado(S.RESOLVIDO, conf=0.9).gaps_roteamento() == []


def test_sem_rota_nao_tem_status_proposto_e_aceita_so_os_status_permitidos():
    s = TicketState(ticket=T)
    s.set_routing(RoutingDecision(escolhas=[], mensagem_modelo="qual produto?"))
    assert s.proposed_status() is None
    assert SEM_ROTA_STATUS == {S.AGUARDANDO_CLIENTE, S.IMPOSSIVEL, S.ESCALADO_HUMANO}
    with pytest.raises(ValueError, match="sem rota"):
        s.finalize(S.RESOLVIDO)
    assert s.finalize(S.AGUARDANDO_CLIENTE) is S.AGUARDANDO_CLIENTE


def test_finalizar_com_status_diferente_do_proposto_e_recusado():
    s = estado(S.AGUARDANDO_CLIENTE)
    with pytest.raises(ValueError, match="proposto"):
        s.finalize(S.RESOLVIDO)
    assert s.status is S.EM_ANALISE  # nada mudou
    assert s.finalize(S.AGUARDANDO_CLIENTE) is S.AGUARDANDO_CLIENTE


def test_finalizar_sem_argumento_usa_o_proposto():
    assert estado(S.IMPOSSIVEL).finalize() is S.IMPOSSIVEL


CONFLITO_ROTA = Gap(tipo=GapType.CONFLITANTE, descricao="O cliente indicou 'entrega', mas a analise apontou 'defeito'.")


def test_alerta_de_roteamento_entra_nas_lacunas_do_roteamento_junto_da_baixa_confianca():
    s = estado(S.RESOLVIDO, conf=0.2)
    s.set_alertas_roteamento([CONFLITO_ROTA])
    assert s.gaps_roteamento() == [GAP_CLASSIFICACAO_INCERTA, CONFLITO_ROTA]


def test_conflito_do_roteamento_impede_resolvido_como_a_baixa_confianca():
    s = estado(S.RESOLVIDO)
    s.set_alertas_roteamento([CONFLITO_ROTA])
    assert s.proposed_status() is S.AGUARDANDO_CLIENTE
    s2 = estado(S.IMPOSSIVEL)
    s2.set_alertas_roteamento([CONFLITO_ROTA])
    assert s2.proposed_status() is S.IMPOSSIVEL       # nao rebaixa nem promove outros status


def test_alerta_nao_bloqueante_no_roteamento_nao_impede_resolvido():
    s = estado(S.RESOLVIDO)
    s.set_alertas_roteamento([Gap(tipo=GapType.INCOMPLETO, descricao="so informativo")])
    assert s.proposed_status() is S.RESOLVIDO
