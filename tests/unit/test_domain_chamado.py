from src.domain.models import Chamado


def mk(**kw):
    base = dict(id="R1", linha_csv=2, texto="Meu mouse veio quebrado", produto="Mouse gamer",
                categoria_produto="game", vendedor="Loja X", tipo_vendedor="vendedor",
                tipo_cliente="padrao", classe="divergente_defeito",
                categoria_informada="divergente_defeito")
    base.update(kw)
    return Chamado(**base)


def test_conteudo_indexado_e_so_o_relato_sem_produto_e_sem_rotulo():
    # Medido (leave-one-out, base inteira): cada produto aparece em 3 a 5 classes; com o nome do produto no
    # indice, o vizinho mais proximo acertava a classe em 58% dos casos; so com o relato, em 93%.
    c = mk().conteudo_indexado()
    assert c == "Meu mouse veio quebrado"
    assert "Mouse gamer" not in c and "game" not in c
    assert "divergente_defeito" not in c  # rotulo e metadado, nao entra no texto indexado


def test_chamado_vira_evidencia_com_score_e_fonte():
    e = mk().como_evidencia(0.62)
    assert (e.chunk_id, e.linha_csv, e.score, e.classe) == ("R1", 2, 0.62, "divergente_defeito")
    assert e.texto == "Meu mouse veio quebrado"


import pytest  # noqa: E402


@pytest.mark.parametrize("preco,esperado", [("81,53", "R$ 81,53"), ("1095,03", "R$ 1.095,03"), ("12,5", "R$ 12,50"),
                                            ("99", "R$ 99,00"), (None, None)])
def test_preco_do_csv_vira_valor_em_reais_como_as_politicas_escrevem(preco, esperado):
    assert mk(preco=preco).valor_pago == esperado


def test_chamado_leva_ao_fluxo_os_dados_que_escolhem_a_regra_mas_nunca_o_rotulo():
    campos = mk(preco="81,53", data_abertura="2026-07-26", data_compra="2026-07-01").campos_do_ticket()
    assert campos["valor_pago"] == "R$ 81,53" and campos["data_abertura"] == "2026-07-26"
    assert campos["categoria_produto"] == "game" and "classe" not in campos


def test_csv_real_traz_preco_e_datas_de_todos_os_chamados():
    from pathlib import Path

    from src.adapters.csv_source import CsvKnowledgeSource
    cs = CsvKnowledgeSource(Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv").load()
    assert all(c.valor_pago and c.data_abertura and c.data_compra for c in cs)
