import pytest
from pydantic import ValidationError

from src.domain.area import Area
from src.domain.gaps import detect_retrieval_gaps
from src.domain.models import Evidence, GapType
from src.domain.policy import LIMIARES, Limiares
from src.domain.routing import AreaChoice, RoutingDecision


def ev(score):
    return Evidence(chunk_id="R1", linha_csv=2, score=score, texto="t", classe="entrega")


def test_limiares_padrao_vivem_no_dominio_e_sao_validados():
    assert 0 < LIMIARES.recuperacao_minima < 1 and 0 < LIMIARES.confianca_minima < 1
    with pytest.raises(ValidationError):
        Limiares(recuperacao_minima=1.5, confianca_minima=0.5)


def test_deteccao_de_recuperacao_fraca_usa_limiar_do_dominio_por_padrao():
    abaixo, acima = LIMIARES.recuperacao_minima - 0.01, LIMIARES.recuperacao_minima + 0.01
    assert [g.tipo for g in detect_retrieval_gaps([ev(abaixo)])] == [GapType.RECUPERACAO_FRACA]
    assert detect_retrieval_gaps([ev(acima)]) == []


def test_baixa_confianca_usa_limiar_do_dominio_por_padrao():
    def r(c):
        return RoutingDecision(escolhas=[AreaChoice(area=Area.ENTREGA, confianca=c, justificativa="j")])
    assert r(LIMIARES.confianca_minima - 0.01).baixa_confianca()
    assert not r(LIMIARES.confianca_minima + 0.01).baixa_confianca()
