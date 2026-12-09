import hashlib
from pathlib import Path

import pytest

from src.adapters.csv_source import CsvKnowledgeSource
from src.domain.errors import KnowledgeBaseError

ROOT = Path(__file__).resolve().parents[2]
CSV = ROOT / "data" / "chamados-200.csv"


def test_le_os_200_chamados_do_csv_original_com_acentos_e_linha_correta():
    cs = CsvKnowledgeSource(CSV).load()
    assert len(cs) == 200
    primeiro = cs[0]
    assert (primeiro.id, primeiro.linha_csv, primeiro.classe) == ("R00144", 2, "artigo_proibido")
    assert any("ç" in c.texto or "ã" in c.texto for c in cs)
    assert "Armazém 21" in {c.vendedor for c in cs}


def test_csv_original_permanece_inalterado():
    esperado = (ROOT / "tests" / "csv.sha256").read_text().split()[0]
    assert hashlib.sha256(CSV.read_bytes()).hexdigest() == esperado


def test_arquivo_inexistente_gera_erro_claro(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="nao encontrado"):
        CsvKnowledgeSource(tmp_path / "nao-existe.csv").load()


def test_coluna_obrigatoria_ausente_gera_erro_claro(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("id_reclamacao;texto_reclamacao\nR1;oi\n", encoding="utf-8")
    with pytest.raises(KnowledgeBaseError, match="colunas ausentes"):
        CsvKnowledgeSource(f).load()


def test_linha_sem_texto_e_rejeitada_nao_silenciada(tmp_path):
    cab = "id_reclamacao;id_produto;nome_produto;categoria_produto;vendedor;tipo_vendedor;tipo_cliente;texto_reclamacao;categoria_informada_cliente;classe\n"  # noqa: E501
    f = tmp_path / "x.csv"
    f.write_text(cab + "R1;P1;Nome;game;V;vendedor;padrao;;entrega;entrega\n", encoding="utf-8")
    with pytest.raises(KnowledgeBaseError, match="R1"):
        CsvKnowledgeSource(f).load()
