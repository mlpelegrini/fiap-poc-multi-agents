from src.domain.area import Area
from src.domain.gaps import conflitos_do_roteamento, detect_retrieval_gaps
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


# ---- conflitos do roteamento: verificados UMA vez por chamado, contra o conjunto de areas roteadas ----
def test_categoria_informada_nao_coberta_por_nenhuma_area_roteada_e_conflito():
    t = Ticket(id="T", texto="x", categoria_informada="entrega")
    gaps = conflitos_do_roteamento(t, [Area.DEFEITO], [])
    assert [g.tipo for g in gaps] == [GapType.CONFLITANTE]
    assert "entrega" in gaps[0].descricao and "defeito" in gaps[0].descricao


def test_categoria_informada_coberta_por_outra_area_da_rota_multiarea_nao_e_conflito():
    # caso R00002: cliente disse 'entrega'; a rota foi entrega + devolucao. Antes, a area de devolucao
    # acusava conflito sozinha, embora a categoria do cliente estivesse atendida pela rota.
    t = Ticket(id="T", texto="x", categoria_informada="entrega")
    assert conflitos_do_roteamento(t, [Area.ENTREGA, Area.DEVOLUCAO_RESSARCIMENTO], []) == []


def test_categoria_informada_sem_area_equivalente_nao_e_conflito():
    # 'falsificado' nao tem tool propria: nao ha como afirmar conflito
    t = Ticket(id="T", texto="x", categoria_informada="falsificado")
    assert conflitos_do_roteamento(t, [Area.DIVERGENTE], []) == []


def test_divergente_e_defeito_compartilham_a_classe_da_base():
    t = Ticket(id="T", texto="x", categoria_informada="divergente_defeito")
    assert conflitos_do_roteamento(t, [Area.DEFEITO], [ev("R1", 0.7, "divergente_defeito")]) == []


def test_caso_mais_parecido_da_base_em_outro_assunto_e_conflito_com_a_rota():
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "fraude_vendedor"), ev("R2", 0.6, "entrega"), ev("R3", 0.5, "entrega")]
    gaps = conflitos_do_roteamento(t, [Area.ENTREGA], evs)
    assert [g.tipo for g in gaps] == [GapType.CONFLITANTE]
    assert "fraude_vendedor" in gaps[0].descricao and "entrega" in gaps[0].descricao


def test_caso_mais_parecido_na_rota_nao_e_conflito_mesmo_com_maioria_fora():
    # Criterio escolhido por medicao (leave-one-out, base inteira, classificador perfeito simulado):
    # vizinho mais proximo fora da rota -> 7% de falso conflito e 98% de deteccao de assunto sem area;
    # maioria dos 5 fora da rota -> 15% e 89%.
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "entrega"), ev("R2", 0.6, "fraude_vendedor"), ev("R3", 0.5, "outros")]
    assert conflitos_do_roteamento(t, [Area.ENTREGA], evs) == []


def test_multiarea_usa_a_uniao_das_areas_e_nao_gera_conflito_garantido():
    # Antes, com os mesmos casos para todas as areas, ao menos uma area de um chamado multiarea
    # SEMPRE acusava conflito. Contra a uniao da rota, casos das duas areas sao coerentes.
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "entrega"), ev("R2", 0.6, "devolucao_ressarcimento"), ev("R3", 0.5, "entrega"),
           ev("R4", 0.5, "devolucao_ressarcimento"), ev("R5", 0.4, "outros")]
    assert conflitos_do_roteamento(t, [Area.ENTREGA, Area.DEVOLUCAO_RESSARCIMENTO], evs) == []


def test_evidencias_coerentes_com_a_rota_nao_geram_conflito():
    t = Ticket(id="T", texto="x")
    evs = [ev("R1", 0.7, "entrega"), ev("R2", 0.6, "entrega"), ev("R3", 0.5, "outros")]
    assert conflitos_do_roteamento(t, [Area.ENTREGA], evs) == []


def test_sem_rota_nao_ha_conflito_de_roteamento():
    t = Ticket(id="T", texto="x", categoria_informada="entrega")
    assert conflitos_do_roteamento(t, [], [ev("R1", 0.7, "outros")]) == []


def test_conflitos_genuinos_simultaneos_aparecem_os_dois():
    t = Ticket(id="T", texto="x", categoria_informada="entrega")
    evs = [ev("R1", 0.7, "outros"), ev("R2", 0.6, "outros"), ev("R3", 0.5, "divergente_defeito")]
    assert len(conflitos_do_roteamento(t, [Area.DEFEITO], evs)) == 2
