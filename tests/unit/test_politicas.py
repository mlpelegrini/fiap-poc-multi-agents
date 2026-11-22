"""Politicas oficiais (central de documentos de KM&PE): vigencia, curadoria, trechos, busca e fundamentacao."""
import json
from pathlib import Path

import pytest

from src.adapters.central_documentos import PoliticaCentral, carregar_central, dividir_em_trechos
from src.domain.area import Area
from src.domain.errors import KnowledgeBaseError
from src.domain.fundamentacao import prazos_nao_fundamentados
from src.domain.parecer import Parecer
from src.domain.politica import DocumentoCentral, RegraPolitica, vigencia_do_manifesto
from src.domain.status import TicketStatus as S
from tests.fakes.embedding import HashEmbedding
from tests.fakes.politicas import APLICADA, REGRA

RAIZ = Path(__file__).resolve().parents[2]
CENTRAL, CURADORIA = RAIZ / "data" / "central-documentos", RAIZ / "data" / "curadoria-central.json"


# ---------- dominio: vigencia ----------
@pytest.mark.parametrize("valor,esperado", [
    ("2026-01-01/", ("2026-01-01", None)), ("2026-07-01/9999-12-31", ("2026-07-01", "9999-12-31")),
    ("2025-01-01/2025-12-31", ("2025-01-01", "2025-12-31")), ("", (None, None))])
def test_vigencia_do_manifesto(valor, esperado):
    assert vigencia_do_manifesto(valor) == esperado


def test_documento_vale_so_dentro_da_vigencia_e_revogado_vale_na_epoca_dele():
    v2 = DocumentoCentral(id="rev-dev-v2", titulo="t", publico="revogada",
                          vigencia_inicio="2026-01-01", vigencia_fim="2026-06-30")
    v3 = DocumentoCentral(id="pol-dev-03", titulo="t", publico="cliente", vigencia_inicio="2026-07-01")
    assert v2.vigente_em("2026-05-15") and not v3.vigente_em("2026-05-15")
    assert not v2.vigente_em("2026-07-01") and v3.vigente_em("2026-07-01") and v3.vigente_em("2030-01-01")
    assert not DocumentoCentral(id="ven-x", titulo="t", publico="vendedor").vigente_em("2026-07-01")


def test_trecho_tem_fonte_rastreavel_no_documento_oficial():
    assert REGRA.fonte == "central-documentos/pol-teste-01.md#1-1-atraso"


def test_trecho_e_imutavel():
    with pytest.raises(Exception):
        REGRA.texto = "outro"   # type: ignore[misc]


def test_resolvido_exige_regra_aplicada_e_o_caso_citado_e_opcional():
    with pytest.raises(ValueError, match="regra"):
        Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO)
    p = Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO, regras_aplicadas=[APLICADA])
    assert p.evidencias == [] and p.regras_aplicadas == [APLICADA]


def test_regra_aplicada_exige_justificativa_de_como_se_aplica_e_herda_a_fonte():
    from src.domain.politica import RegraAplicada
    assert APLICADA.fonte == REGRA.fonte
    with pytest.raises(ValueError):
        RegraAplicada(regra=REGRA, como_se_aplica="   ")


# ---------- divisao em trechos ----------
DOC = """# Politica X (POL X 01)

Vigente a partir de 01/01/2026.

---

## Secao 1. Prazos

Excecao. Produto aberto nao tem arrependimento.

### 1.1 Prazo geral
Ate 7 dias corridos.

| Faixa | Prazo |
|---|---|
| Ate R$ 100,00 | 5 dias uteis |

### 1.2 Como pedir
Abra um chamado.

## Definicoes
**Cliente** e quem compra.

## Perguntas Frequentes

**Posso desistir?**

Sim, em 7 dias.

**O frete volta?**

Sim.
"""


def test_cada_clausula_vira_um_trecho_com_a_secao_como_contexto_e_a_tabela_inteira():
    t = {x.id: x for x in dividir_em_trechos("pol-x-01", DOC)}
    assert t["pol-x-01#1-1-prazo-geral"].titulo == "Secao 1. Prazos > 1.1 Prazo geral"
    assert "| Ate R$ 100,00 | 5 dias uteis |" in t["pol-x-01#1-1-prazo-geral"].texto
    assert all(x.documento == "pol-x-01" for x in t.values())


def test_abertura_da_secao_antes_da_primeira_clausula_vira_trecho_proprio():
    # e onde mora, por exemplo, a excecao do 'lacre rompido' da POL DEV 03
    t = {x.id: x for x in dividir_em_trechos("pol-x-01", DOC)}
    assert "Produto aberto" in t["pol-x-01#secao-1-prazos"].texto
    assert "Vigente a partir" in t["pol-x-01#inicio"].texto


def test_perguntas_frequentes_viram_um_trecho_por_pergunta():
    faq = [x for x in dividir_em_trechos("pol-x-01", DOC) if x.titulo == "Perguntas Frequentes"]
    assert [x.texto.splitlines()[0] for x in faq] == ["**Posso desistir?**", "**O frete volta?**"]
    assert [x.id for x in faq] == ["pol-x-01#perguntas-frequentes-1", "pol-x-01#perguntas-frequentes-2"]


def test_ids_de_trecho_sao_unicos_mesmo_com_titulos_repetidos():
    ids = [x.id for x in dividir_em_trechos("d", "## A\nx\n## A\ny\n### Sem numero\nz\n### Sem numero\nw\n")]
    assert len(ids) == len(set(ids)) == 4


# ---------- curadoria real ----------
def test_curadoria_real_so_traz_documentos_do_cliente_e_cobre_as_cinco_areas():
    docs, trechos = carregar_central(CENTRAL, CURADORIA)
    assert {d.publico for d in docs} == {"cliente", "revogada"}
    assert not [d.id for d in docs if d.id.startswith(("ven-", "ins-", "blog-"))]
    ids = [t.id for t in trechos]
    assert len(ids) == len(set(ids)) and {t.documento for t in trechos} == {d.id for d in docs}
    for area in Area:   # toda area tem politica vigente nas datas dos chamados da base e hoje
        for data in ("2026-03-01", "2026-09-04"):
            assert any(area in d.areas and d.vigente_em(data) for d in docs), (area, data)


def test_a_central_original_fica_intacta_e_a_curadoria_e_um_arquivo_a_parte():
    manifesto = json.loads((CENTRAL / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifesto) == 44 and all((CENTRAL / f"{i}.md").is_file() for i in manifesto)


def _central_com(tmp_path: Path, manifesto: dict, areas: dict, publicos=("cliente",)) -> tuple[Path, Path]:
    d = tmp_path / "central"
    d.mkdir()
    (d / "manifest.json").write_text(json.dumps(manifesto), encoding="utf-8")
    for i in manifesto:
        (d / f"{i}.md").write_text("# T\n\n## 1. Regra\nTexto da regra.\n", encoding="utf-8")
    c = tmp_path / "curadoria.json"
    c.write_text(json.dumps({"publicos": list(publicos), "areas": areas}), encoding="utf-8")
    return d, c


M = {"pol-a-01": {"titulo": "A", "publico": "cliente", "vigencia": "2026-01-01/"},
     "ven-b": {"titulo": "B", "publico": "vendedor", "vigencia": ""}}


def test_documento_curado_sem_area_falha_alto(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="sem area"):
        carregar_central(*_central_com(tmp_path, M, {}))


def test_area_invalida_ou_documento_fora_da_curadoria_falha_alto(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="area invalida"):
        carregar_central(*_central_com(tmp_path, M, {"pol-a-01": ["promocao"]}))


def test_curadoria_citando_documento_de_outro_publico_falha_alto(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="fora da curadoria"):
        carregar_central(*_central_com(tmp_path, M, {"pol-a-01": ["*"], "ven-b": ["entrega"]}))


def test_documento_de_publico_nao_curado_fica_fora(tmp_path):
    docs, _ = carregar_central(*_central_com(tmp_path, M, {"pol-a-01": ["*"]}))
    assert [d.id for d in docs] == ["pol-a-01"] and docs[0].areas == frozenset(Area)


def test_central_ausente_falha_alto(tmp_path):
    with pytest.raises(KnowledgeBaseError, match="nao encontrado"):
        carregar_central(tmp_path / "nao-existe", CURADORIA)


# ---------- busca por area e vigencia ----------
@pytest.fixture(scope="module")
def central():
    return PoliticaCentral(*carregar_central(CENTRAL, CURADORIA), HashEmbedding())


def test_busca_so_traz_documentos_da_area(central):
    docs_entrega = {t.documento for t in central.vigentes(Area.ENTREGA, "2026-09-04")}
    assert "pol-ent-02" in docs_entrega and "pol-pro-05" not in docs_entrega and "pol-dev-03" not in docs_entrega
    achados = central.buscar("meu pedido atrasou e o rastreio parou", Area.ENTREGA, "2026-09-04", 6)
    assert achados and {t.documento for t in achados} <= docs_entrega


def test_busca_usa_a_versao_vigente_na_data_do_chamado(central):
    maio = {t.documento for t in central.vigentes(Area.DEVOLUCAO_RESSARCIMENTO, "2026-05-15")}
    hoje = {t.documento for t in central.vigentes(Area.DEVOLUCAO_RESSARCIMENTO, "2026-09-04")}
    assert "rev-dev-v2" in maio and "pol-dev-03" not in maio and "com-2026-014" not in maio
    assert "pol-dev-03" in hoje and "rev-dev-v2" not in hoje and "com-2026-014" in hoje
    teto_maio = central.buscar("teto de reembolso do plano padrao", Area.DEVOLUCAO_RESSARCIMENTO, "2026-05-15", 6)
    assert all(t.documento != "pol-dev-03" for t in teto_maio)


def test_comunicado_temporario_so_vale_na_janela_dele(central):
    assert "com-2026-016" in {t.documento for t in central.vigentes(Area.ENTREGA, "2026-07-22")}
    assert "com-2026-016" not in {t.documento for t in central.vigentes(Area.ENTREGA, "2026-09-04")}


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


def test_regra_teste_e_trecho_de_dominio_tipado():
    assert isinstance(REGRA, RegraPolitica) and REGRA.documento == "pol-teste-01"


@pytest.mark.parametrize("texto,fonte", [
    ("O teto e de R$ 2.000,00 por compra.", "O teto de R$ 2.000,00 por compra aplica-se ao plano padrao."),
    ("Acima de R$ 4.000,00 ha analise.", "teto de R$ 4.000,00 por compra"),
    ("Ate R$ 100,00 o reembolso sai em 5 dias uteis.", "| Ate R$ 100,00 | Reembolso integral, em 5 dias uteis |"),
    ("Garantia de 180 dias.", "Itens game seguem o prazo de 180 dias."),
])
def test_valor_com_separador_de_milhar_que_esta_na_fonte_e_fundamentado(texto, fonte):
    # bug real (R00194, AV-05): '2.000,00' da politica virava '2.000' e '00' e o valor parecia inventado
    assert prazos_nao_fundamentados(texto, [fonte]) == []


def test_valor_com_milhar_diferente_do_da_fonte_continua_barrado():
    assert prazos_nao_fundamentados("O teto e de R$ 2.000,00.", ["teto de R$ 4.000,00"]) == ["2.000,00"]
