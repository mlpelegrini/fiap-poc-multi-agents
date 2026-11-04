import pytest

from src.domain.area import Area
from src.domain.models import Gap, GapType
from src.domain.parecer import Parecer
from src.domain.status import TicketStatus as S
from src.domain.status_rules import consolidate_status, validate_transition


def p(status, area=Area.ENTREGA, gaps=()):
    return Parecer(area=area, conclusao="c", status_sugerido=status, evidencias=[], gaps=list(gaps))


def test_parecer_resolvido_exige_evidencia_ou_nao_pode_ser_resolvido():
    # RESOLVIDO sem nenhuma evidencia citada e proibido (resposta sem fundamento)
    with pytest.raises(ValueError):
        p(S.RESOLVIDO)


def test_parecer_nao_aceita_status_nao_final():
    with pytest.raises(ValueError):
        p(S.EM_ANALISE)


@pytest.mark.parametrize("sts,esperado", [
    ([S.AGUARDANDO_CLIENTE], S.AGUARDANDO_CLIENTE),
    ([S.AGUARDANDO_CLIENTE, S.IMPOSSIVEL], S.IMPOSSIVEL),
    ([S.IMPOSSIVEL, S.ESCALADO_HUMANO], S.ESCALADO_HUMANO),
    ([S.AGUARDANDO_CLIENTE, S.ERRO, S.ESCALADO_HUMANO], S.ERRO),
])
def test_status_consolidado_segue_precedencia_do_pior_caso(sts, esperado):
    assert consolidate_status([p(s) for s in sts]) is esperado


def test_consolidar_sem_pareceres_e_erro_explicito():
    assert consolidate_status([]) is S.ERRO


def test_gap_de_erro_em_algum_parecer_forca_erro():
    g = Gap(tipo=GapType.ERRO, descricao="falha")
    assert consolidate_status([p(S.AGUARDANDO_CLIENTE, gaps=[g])]) is S.ERRO


def test_transicoes():
    validate_transition(S.EM_ANALISE, S.RESOLVIDO)
    validate_transition(S.EM_ANALISE, S.ERRO)
    with pytest.raises(ValueError):
        validate_transition(S.RESOLVIDO, S.ERRO)  # final nao muda
    with pytest.raises(ValueError):
        validate_transition(S.EM_ANALISE, S.EM_ANALISE)
