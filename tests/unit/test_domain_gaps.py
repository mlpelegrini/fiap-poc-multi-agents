from src.domain.area import Area
from src.domain.gaps import detect_conflicts, detect_retrieval_gaps
from src.domain.models import Evidence, GapType, Ticket


def ev(cid, score, classe="entrega", linha=2):
    return Evidence(chunk_id=cid, linha_csv=linha, score=score, texto="t", classe=classe)


def test_sem_evidencia_gera_lacuna_ausente():
    gaps = detect_retrieval_gaps([], limiar=0.35)
    assert [g.tipo for g in gaps] == [GapType.AUSENTE]


def test_melhor_score_abaixo_do_limiar_gera_recuperacao_fraca():
    gaps = detect_retrieval_gaps([ev("R1", 0.2), ev("R2", 0.1)], limiar=0.35)
    assert [g.tipo for g in gaps] == [GapType.RECUPERACAO_FRACA]


def test_recuperacao_boa_nao_gera_lacuna():
    assert detect_retrieval_gaps([ev("R1", 0.6), ev("R2", 0.1)], limiar=0.35) == []


def test_conflito_entre_categoria_informada_e_area_roteada():
    t = Ticket(id="T", texto="x", categoria_informada="entrega")
    gaps = detect_conflicts(t, Area.DEFEITO, [ev("R1", 0.7, "divergente_defeito")])
    assert [g.tipo for g in gaps] == [GapType.CONFLITANTE]
    assert "entrega" in gaps[0].descricao


def test_categoria_informada_sem_area_equivalente_nao_e_conflito():
    # 'falsificado' nao tem tool propria: nao ha como afirmar conflito
    t = Ticket(id="T", texto="x", categoria_informada="falsificado")
    assert detect_conflicts(t, Area.DIVERGENTE, [ev("R1", 0.7, "divergente_defeito")]) == []


def test_divergente_e_defeito_compartilham_a_classe_da_base():
    t = Ticket(id="T", texto="x", categoria_informada="divergente_defeito")
    assert detect_conflicts(t, Area.DEFEITO, [ev("R1", 0.7, "divergente_defeito")]) == []


def test_conflito_entre_trechos_quando_maioria_nao_corresponde_a_area():
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "entrega"), ev("R2", 0.6, "fraude_vendedor"), ev("R3", 0.5, "outros")]
    gaps = detect_conflicts(t, Area.ENTREGA, evs)
    assert [g.tipo for g in gaps] == [GapType.CONFLITANTE]
    assert "fraude_vendedor" in gaps[0].descricao and "outros" in gaps[0].descricao


def test_evidencias_coerentes_com_a_area_nao_geram_conflito():
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "entrega"), ev("R2", 0.6, "entrega"), ev("R3", 0.5, "outros")]
    assert detect_conflicts(t, Area.ENTREGA, evs) == []
