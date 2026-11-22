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
