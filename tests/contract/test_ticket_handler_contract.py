"""Contrato da porta de entrada: o fake e o ProcessTicket real devolvem resultados coerentes."""
import pytest

from src.application.area_agent import build_area_agents
from src.application.classifier import Classifier
from src.application.composer import Composer
from src.application.process_ticket import ProcessTicket
from src.domain.models import Ticket
from tests.fakes.handler import FakeHandler
from tests.fakes.llm import ScriptedLLM
from tests.fakes.retriever import InMemoryRetriever
from tests.fakes.politicas import POLITICA_TESTE
from tests.fakes.trace import InMemoryTrace
from tests.unit.test_process_ticket import BASE, LIMIARES_BAIXOS, final, parecer, rota

TICKET = Ticket(id="T1", texto="pedido atrasado e o rastreio parou sem atualizar", produto="Mouse")


def _real():
    r = InMemoryRetriever()
    r.index(BASE)
    return ProcessTicket(Classifier(ScriptedLLM(rota("entrega"))),
                         build_area_agents(ScriptedLLM(parecer(), parecer()), r, k=3, limiares=LIMIARES_BAIXOS,
                                           politicas=POLITICA_TESTE),
                         Composer(ScriptedLLM(final(avisos=["a", "b", "c", "d"]))), InMemoryTrace(), retriever=r, k=3)


@pytest.fixture(params=["fake", "process_ticket"])
def handler(request):
    return FakeHandler() if request.param == "fake" else _real()


def test_handle_devolve_resultado_final_e_coerente(handler):
    res = handler.handle(TICKET)
    assert res.ticket_id == "T1" and res.execucao
    assert res.status.is_final and res.resposta.status is res.status
    assert res.areas and all(isinstance(a, str) for a in res.areas)


def test_handle_aceita_excluir_ids(handler):
    assert handler.handle(TICKET, excluir_ids=frozenset({"R1"})).status.is_final
