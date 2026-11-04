"""Criterios de pausa para o operador, calculados so a partir do estado real do fluxo."""
import pytest

from src.domain.hitl import SinaisFluxo, motivos_de_pausa
from src.domain.policy import LIMIARES
from src.domain.status import TicketStatus as S


def sinais(status=S.RESOLVIDO, confianca=0.9, areas=1, gaps=()):
    return SinaisFluxo(status=status, confianca_minima=confianca, n_areas=areas, tipos_de_lacuna=list(gaps))


def test_fluxo_limpo_nao_pausa():
    assert motivos_de_pausa(sinais()) == []


@pytest.mark.parametrize("status", [S.RESOLVIDO, S.AGUARDANDO_CLIENTE, S.IMPOSSIVEL])
def test_status_sem_risco_nao_pausa(status):
    assert motivos_de_pausa(sinais(status)) == []


def test_escalado_e_erro_pausam():
    assert motivos_de_pausa(sinais(S.ESCALADO_HUMANO)) == ["status_escalado_humano"]
    assert motivos_de_pausa(sinais(S.ERRO)) == ["status_erro"]


def test_baixa_confianca_usa_o_limiar_do_dominio():
    assert motivos_de_pausa(sinais(confianca=LIMIARES.confianca_minima - 0.01)) == ["baixa_confianca"]
    assert motivos_de_pausa(sinais(confianca=LIMIARES.confianca_minima)) == []


def test_sem_rota_nao_tem_confianca_e_nao_pausa_por_ela():
    assert motivos_de_pausa(sinais(confianca=None, areas=0)) == []


def test_multiarea_pausa():
    assert motivos_de_pausa(sinais(areas=2)) == ["multiarea"]


def test_lacunas_conflitante_e_recuperacao_fraca_pausam_mas_ausente_nao():
    assert motivos_de_pausa(sinais(gaps=["conflitante"])) == ["lacuna_conflitante"]
    assert motivos_de_pausa(sinais(gaps=["recuperacao_fraca"])) == ["recuperacao_fraca"]
    assert motivos_de_pausa(sinais(gaps=["ausente", "incompleto"])) == []


def test_varios_motivos_sao_todos_listados_sem_duplicar_e_em_ordem_fixa():
    m = motivos_de_pausa(sinais(S.ESCALADO_HUMANO, confianca=0.1, areas=3,
                                gaps=["recuperacao_fraca", "conflitante", "conflitante"]))
    assert m == ["status_escalado_humano", "baixa_confianca", "multiarea", "lacuna_conflitante", "recuperacao_fraca"]
