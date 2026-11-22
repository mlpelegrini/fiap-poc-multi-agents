"""Politicas por area: leitura dos .md, regra de dominio e fundamentacao de prazos/valores."""
from pathlib import Path

import pytest

from src.adapters.politicas_md import MarkdownPoliticas
from src.domain.area import Area
from src.domain.errors import KnowledgeBaseError
from src.domain.fundamentacao import prazos_nao_fundamentados
from src.domain.parecer import Parecer
from src.domain.politica import RegraPolitica
from src.domain.status import TicketStatus as S
from tests.fakes.politicas import APLICADA, REGRA

REAIS = Path(__file__).resolve().parents[2] / "data" / "politicas"


# ---------- adaptador ----------
def test_politicas_reais_cobrem_as_cinco_areas_com_ids_unicos_e_conteudo():
    pol = MarkdownPoliticas(REAIS).load()
    assert set(pol) == set(Area)
    ids = [r.id for regras in pol.values() for r in regras]
    assert len(ids) == len(set(ids)) and all(i.startswith("POL-") for i in ids)
    assert all(r.titulo and len(r.texto) > 40 for regras in pol.values() for r in regras)
    assert all(r.area is a for a, regras in pol.items() for r in regras)


def test_politicas_reais_so_dependem_de_dados_que_o_sistema_tem_ou_pode_pedir():
    # nenhum Ticket carrega preco: regra com limite em R$ seria inaplicavel (e convite a inventar)
    pol = MarkdownPoliticas(REAIS).load()
    assert not [r.id for regras in pol.values() for r in regras if "R$" in r.texto]


def _escrever(d: Path, **arquivos: str) -> Path:
    for nome, conteudo in arquivos.items():
        (d / f"{nome}.md").write_text(conteudo, encoding="utf-8")
    return d


def _todas(d: Path, **substituir: str) -> Path:
    base = {a.value: f"# t\n\n## POL-{a.name}-01 Titulo {a.value}\nTexto da regra de {a.value}.\nSegunda linha.\n"
            for a in Area}
    base.update(substituir)
    return _escrever(d, **base)


def test_le_cada_secao_como_uma_regra_com_titulo_e_texto(tmp_path):
    pol = MarkdownPoliticas(_todas(tmp_path, entrega=(
        "# Politica\n\nOrigem: grupo.\n\n## POL-E-01 Atraso\nLinha um.\nLinha dois.\n\n## POL-E-02 Rastreio\nOutra.\n"))).load()
    assert [(r.id, r.titulo, r.texto) for r in pol[Area.ENTREGA]] == [
        ("POL-E-01", "Atraso", "Linha um. Linha dois."), ("POL-E-02", "Rastreio", "Outra.")]


def test_falta_de_politica_de_uma_area_falha_cedo(tmp_path):
    _todas(tmp_path)
    (tmp_path / "defeito.md").unlink()
    with pytest.raises(KnowledgeBaseError, match="defeito"):
        MarkdownPoliticas(tmp_path).load()


def test_id_repetido_ou_arquivo_sem_regra_falha_cedo(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="repetido"):
        MarkdownPoliticas(_todas(tmp_path, defeito="## POL-ENTREGA-01 x\nTexto.\n")).load()
    with pytest.raises(KnowledgeBaseError, match="nenhuma regra"):
        MarkdownPoliticas(_todas(tmp_path, defeito="# so titulo\nsem secoes\n")).load()


# ---------- dominio ----------
def test_regra_tem_fonte_rastreavel():
    assert REGRA.fonte == "politicas/entrega.md#POL-TESTE-01"


def test_resolvido_exige_regra_aplicada_e_o_caso_citado_e_opcional():
    with pytest.raises(ValueError, match="regra"):
        Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO)
    p = Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO, regras_aplicadas=[APLICADA])
    assert p.evidencias == [] and p.regras_aplicadas == [APLICADA]


def test_regra_e_imutavel():
    with pytest.raises(Exception):
        REGRA.texto = "outro"   # type: ignore[misc]


# ---------- fundamentacao de prazos e valores ----------
@pytest.mark.parametrize("texto,fontes,esperado", [
    ("Voce tem 7 dias para desistir.", ["ate 7 dias corridos"], []),
    ("O reembolso sai em 15 dias uteis.", ["ate 7 dias corridos"], ["15"]),        # prazo inventado
    ("Reembolsaremos R$ 50,00.", ["texto sem valor"], ["50,00"]),                    # valor inventado
    ("Envie 2 fotos e 1 video.", [], []),                                            # quantidade nao e prazo
    ("Comprei ha 20 dias.", ["comprei ha 20 dias e nao chegou"], []),               # veio do proprio cliente
    ("Aguarde 48 horas ou 10%.", ["texto"], ["48", "10"]),
])
def test_prazos_e_valores_precisam_vir_das_fontes(texto, fontes, esperado):
    assert prazos_nao_fundamentados(texto, fontes) == esperado


def test_regra_teste_e_politica_de_dominio_imutavel_e_tipada():
    assert isinstance(REGRA, RegraPolitica) and REGRA.area is Area.ENTREGA



def test_regra_aplicada_exige_justificativa_de_como_se_aplica_e_herda_a_fonte():
    from src.domain.politica import RegraAplicada
    assert APLICADA.fonte == REGRA.fonte
    with pytest.raises(ValueError):
        RegraAplicada(regra=REGRA, como_se_aplica="   ")
