from src.domain.coherence import GAP_SEM_REGRA_APLICADA, gaps_bloqueantes, incoerencias_do_parecer
from src.domain.models import Gap, GapType
from src.domain.status import TicketStatus as S


def g(tipo):
    return Gap(tipo=tipo, descricao="d")


def test_lacuna_fixa_de_base_sem_politica_e_incompleta_e_nao_bloqueia():
    assert GAP_SEM_REGRA_APLICADA.tipo is GapType.INCOMPLETO
    assert "politica" in GAP_SEM_REGRA_APLICADA.descricao.lower()
    assert gaps_bloqueantes([GAP_SEM_REGRA_APLICADA]) == []


def test_bloqueantes_sao_ausente_conflitante_recuperacao_fraca_e_erro():
    todos = [g(t) for t in GapType]
    assert {x.tipo for x in gaps_bloqueantes(todos)} == {
        GapType.AUSENTE, GapType.CONFLITANTE, GapType.RECUPERACAO_FRACA, GapType.ERRO}


def test_resolvido_com_lacuna_bloqueante_e_incoerente():
    problemas = incoerencias_do_parecer(S.RESOLVIDO, [g(GapType.RECUPERACAO_FRACA)], acoes_cliente=[])
    assert problemas and "RESOLVIDO" in problemas[0]


def test_resolvido_com_lacuna_nao_bloqueante_e_coerente():
    assert incoerencias_do_parecer(S.RESOLVIDO, [GAP_SEM_REGRA_APLICADA], acoes_cliente=[]) == []


def test_aguardando_cliente_exige_acao_clara_para_o_cliente():
    assert incoerencias_do_parecer(S.AGUARDANDO_CLIENTE, [], acoes_cliente=[])
    assert incoerencias_do_parecer(S.AGUARDANDO_CLIENTE, [], acoes_cliente=["   "])
    assert incoerencias_do_parecer(S.AGUARDANDO_CLIENTE, [], acoes_cliente=["Envie o numero do pedido"]) == []


def test_status_nao_final_e_incoerente_em_parecer():
    assert incoerencias_do_parecer(S.EM_ANALISE, [], acoes_cliente=[])


def test_resolvido_sem_regra_da_politica_aplicada_e_incoerente():
    # o caso anterior mostra um padrao; a decisao precisa de uma regra
    assert incoerencias_do_parecer(S.RESOLVIDO, [], acoes_cliente=[], n_regras=0)
    assert incoerencias_do_parecer(S.RESOLVIDO, [], acoes_cliente=[], n_regras=1) == []
    assert incoerencias_do_parecer(S.IMPOSSIVEL, [], acoes_cliente=[], n_regras=0) == []
