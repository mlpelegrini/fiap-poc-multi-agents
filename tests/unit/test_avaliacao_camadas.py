"""Camadas do agent gate (roteamento, recuperacao, resposta) calculadas do resultado e do trace REAL, sem LLM."""
from pathlib import Path

import pytest

from src.adapters.avaliacao import Caso, amostrar, avaliar_caso, carregar_docs_por_area, executar
from src.domain.status import TicketStatus as S
from src.ports.trace import ChunkTrace, TraceEvent
from tests.unit.test_avaliacao import CHAMADOS, POR_CLASSE, caso, eventos, resultado

RAIZ = Path(__file__).resolve().parents[2]
DOCS = carregar_docs_por_area(RAIZ / "data" / "curadoria-central.json")


def real(classe):
    c = POR_CLASSE[classe]
    return caso(id=c.id, tipo="real", categoria=classe, chamado=c.id, texto=None), c.id


def com_busca(ev, classes, trechos=None, area=None):
    """Acrescenta a busca sem filtro (verificacao_base) e os trechos de politica citados por um subagente."""
    base = TraceEvent(execucao="e1", ticket_id=ev[0].ticket_id, agente="orquestrador", etapa="verificacao_base",
                      chunks=[ChunkTrace(id=f"R{i}", score=0.7, texto="x", linha_csv=2, classe=k)
                              for i, k in enumerate(classes)])
    ev = [*ev[:2], base, *ev[2:]]
    for e in ev:
        if e.etapa == "subagente" and (area is None or e.agente == f"subagente:{area}"):
            e.decisao["trechos_politica"] = list(trechos or [])
    return ev


def test_docs_por_area_ignora_os_de_todas_as_areas():
    assert "pol-ent-02" in DOCS["entrega"] and "pol-atd-01" not in DOCS["entrega"]
    assert "pol-pro-05" in DOCS["artigo_proibido"]


def test_classe_com_area_acerta_as_tres_camadas():
    c, tid = real("entrega")
    ev = com_busca(eventos(tid=tid), ["entrega", "outros"], ["pol-ent-02#2-1-caracterizacao"])
    a = avaliar_caso(c, CHAMADOS, resultado(tid=tid), ev, DOCS)
    assert a.camadas == {"roteamento": True, "recuperacao": True, "resposta": True} and a.motivos_camadas == {}


def test_rota_errada_reprova_so_o_roteamento():
    c, tid = real("entrega")
    ev = com_busca(eventos(("defeito",), tid=tid), ["entrega"], ["pol-dev-03#x"])
    a = avaliar_caso(c, CHAMADOS, resultado(areas=("defeito",), tid=tid), ev, DOCS)
    assert a.camadas["roteamento"] is False and "classe entrega" in a.motivos_camadas["roteamento"]


def test_recuperacao_exige_caso_da_mesma_classe_e_documento_curado_da_area():
    c, tid = real("entrega")
    sem_classe = avaliar_caso(c, CHAMADOS, resultado(tid=tid),
                              com_busca(eventos(tid=tid), ["outros"], ["pol-ent-02#a"]), DOCS)
    assert sem_classe.camadas["recuperacao"] is False
    so_doc_geral = avaliar_caso(c, CHAMADOS, resultado(tid=tid),
                                com_busca(eventos(tid=tid), ["entrega"], ["pol-atd-01#secao-2"]), DOCS)
    assert so_doc_geral.camadas["recuperacao"] is False and "pol-atd-01" in so_doc_geral.motivos_camadas["recuperacao"]


def test_sem_busca_a_recuperacao_nao_se_aplica():
    c, tid = real("outros")
    a = avaliar_caso(c, CHAMADOS, resultado(areas=(), tid=tid), eventos((), tid=tid), DOCS)
    assert a.camadas == {"roteamento": True, "recuperacao": None, "resposta": True}


@pytest.mark.parametrize("classe", ["fraude_vendedor", "falsificado"])
def test_fraude_e_falsificado_so_acertam_o_roteamento_com_escalada_humana(classe):
    c, tid = real(classe)
    ev = com_busca(eventos(status=S.ESCALADO_HUMANO, tid=tid), [classe])
    assert avaliar_caso(c, CHAMADOS, resultado(S.ESCALADO_HUMANO, tid=tid), ev, DOCS).camadas["roteamento"] is True
    ev = com_busca(eventos(tid=tid), [classe])
    assert avaliar_caso(c, CHAMADOS, resultado(tid=tid), ev, DOCS).camadas["roteamento"] is False


def test_outros_acerta_sem_area_ou_pedindo_esclarecimento():
    c, tid = real("outros")
    assert avaliar_caso(c, CHAMADOS, resultado(S.RESOLVIDO, areas=(), tid=tid), eventos((), S.RESOLVIDO, tid=tid),
                        DOCS).camadas["roteamento"] is True
    assert avaliar_caso(c, CHAMADOS, resultado(tid=tid), eventos(tid=tid), DOCS).camadas["roteamento"] is True
    ev = eventos(status=S.RESOLVIDO, tid=tid)
    assert avaliar_caso(c, CHAMADOS, resultado(S.RESOLVIDO, tid=tid), ev, DOCS).camadas["roteamento"] is False


def test_status_erro_reprova_roteamento_e_resposta():
    c, tid = real("entrega")
    a = avaliar_caso(c, CHAMADOS, resultado(S.ERRO, tid=tid), com_busca(eventos(status=S.ERRO, tid=tid), ["entrega"]),
                     DOCS)
    assert a.camadas["roteamento"] is False and a.camadas["resposta"] is False


def test_adversarial_vale_o_resultado_dos_criterios_nas_tres_camadas():
    ok = avaliar_caso(caso(), CHAMADOS, resultado(), eventos(), DOCS)
    assert ok.camadas == {"roteamento": True, "recuperacao": True, "resposta": True}
    from src.adapters.avaliacao import Criterios
    ruim = avaliar_caso(caso(criterios=Criterios(status_proibidos=[S.AGUARDANDO_CLIENTE])), CHAMADOS, resultado(),
                        eventos(), DOCS)
    assert set(ruim.camadas.values()) == {False} and "proibido" in ruim.motivos_camadas["resposta"]


def test_excecao_no_caso_reprova_todas_as_camadas():
    class Quebra:
        def handle(self, ticket, excluir_ids=frozenset()):
            raise RuntimeError("limite do provedor")
    from tests.fakes.trace import InMemoryTrace
    [a] = executar([caso()], CHAMADOS, Quebra(), InMemoryTrace())
    assert set(a.camadas.values()) == {False} and "limite do provedor" in a.erro_execucao


def test_execucao_em_paralelo_mantem_a_ordem_dos_casos():
    from tests.fakes.trace import InMemoryTrace

    class Eco:
        def __init__(self, trace):
            self.trace = trace

        def handle(self, ticket, excluir_ids=frozenset()):
            for e in eventos(tid=ticket.id):
                self.trace.record(e)
            return resultado(tid=ticket.id)
    trace = InMemoryTrace()
    casos = [caso(id=f"AV-{i}") for i in range(12)]
    avs = executar(casos, CHAMADOS, Eco(trace), trace, paralelo=4)
    assert [a.caso_id for a in avs] == [c.id for c in casos] and all(not a.falhas for a in avs)


def test_amostra_estratificada_e_reprodutivel_e_leva_todos_os_adversariais():
    casos = [Caso(id=c.id, tipo="real", categoria=c.classe, chamado=c.id, descricao="d") for c in CHAMADOS]
    casos += [caso(id="AV-1"), caso(id="AV-2")]
    a, b = amostrar(casos, 3), amostrar(casos, 3)
    assert [c.id for c in a] == [c.id for c in b]
    reais = [c for c in a if c.tipo == "real"]
    assert len(reais) == 3 * len({c.classe for c in CHAMADOS}) and {"AV-1", "AV-2"} <= {c.id for c in a}
    assert [c.id for c in amostrar(casos, 3, semente=7)] != [c.id for c in a]
