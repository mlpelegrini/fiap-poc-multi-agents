"""Mesmo conjunto de testes contra o fake e o adaptador real."""
from pathlib import Path

import pytest

from src.adapters.csv_source import CsvKnowledgeSource
from src.domain.models import Chamado
from tests.fakes.knowledge import InMemoryKnowledgeSource

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"


def _amostra():
    return [Chamado(id=f"R{i}", linha_csv=i + 2, texto=f"texto {i}", produto="P", categoria_produto="game",
                    vendedor="V", tipo_vendedor="vendedor", tipo_cliente="padrao",
                    classe="entrega", categoria_informada="entrega") for i in range(3)]


@pytest.fixture(params=["fake", "csv"])
def source(request):
    return InMemoryKnowledgeSource(_amostra()) if request.param == "fake" else CsvKnowledgeSource(CSV)


def test_load_devolve_chamados_com_ids_unicos_e_linhas_validas(source):
    cs = source.load()
    assert cs and all(isinstance(c, Chamado) for c in cs)
    assert len({c.id for c in cs}) == len(cs)
    assert all(c.linha_csv >= 2 and c.texto.strip() for c in cs)


def test_load_e_repetivel_e_nao_compartilha_lista_interna(source):
    a = source.load(); a.clear()  # noqa: E702
    assert source.load()
