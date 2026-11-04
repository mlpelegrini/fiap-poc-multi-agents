from src.domain.models import Chamado


def mk(**kw):
    base = dict(id="R1", linha_csv=2, texto="Meu mouse veio quebrado", produto="Mouse gamer",
                categoria_produto="game", vendedor="Loja X", tipo_vendedor="vendedor",
                tipo_cliente="padrao", classe="divergente_defeito",
                categoria_informada="divergente_defeito")
    base.update(kw)
    return Chamado(**base)


def test_conteudo_indexado_inclui_produto_e_texto_mas_nunca_o_rotulo():
    c = mk().conteudo_indexado()
    assert "Mouse gamer" in c and "Meu mouse veio quebrado" in c
    assert "divergente_defeito" not in c  # rotulo e metadado, nao entra no texto indexado


def test_chamado_vira_evidencia_com_score_e_fonte():
    e = mk().como_evidencia(0.62)
    assert (e.chunk_id, e.linha_csv, e.score, e.classe) == ("R1", 2, 0.62, "divergente_defeito")
    assert e.texto == "Meu mouse veio quebrado"
