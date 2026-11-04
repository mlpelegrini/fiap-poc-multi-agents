"""Interface web (adaptador de entrada) sem rede: handler e carregamento do sistema sao dubles de tests/."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.adapters.csv_source import CsvKnowledgeSource
from src.adapters.web import criar_web
from src.domain.errors import ConfigurationError
from src.domain.models import Ticket
from src.domain.resposta import RespostaUsuario, desfecho_para
from src.domain.status import TicketStatus as S
from src.ports.llm import ToolCall
from src.ports.ticket_handler import TicketResult
from src.ports.trace import ChunkTrace, TraceEvent
from tests.fakes.trace import InMemoryTrace

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"
CHAMADOS = CsvKnowledgeSource(CSV).load()


class HandlerComTrace:
    def __init__(self, trace, status=S.AGUARDANDO_CLIENTE):
        self.trace, self.status, self.recebidos = trace, status, []

    def handle(self, ticket: Ticket, excluir_ids=frozenset()):
        self.recebidos.append((ticket, excluir_ids))
        ex = f"ex-{len(self.recebidos)}"
        for etapa, agente, extra in (
                ("ticket_recebido", "orquestrador", {}),
                ("classificacao", "classificador", {"tool_calls": [ToolCall(id="c1", name="entrega", arguments={"confianca": 0.9})]}),
                ("subagente", "subagente:entrega", {"chunks": [ChunkTrace(id="R1", score=0.5, texto="<b>x</b>", linha_csv=2, classe="entrega", usado=True)]}),
                ("status_final", "orquestrador", {"status": self.status.value})):
            self.trace.record(TraceEvent(execucao=ex, ticket_id=ticket.id, agente=agente, etapa=etapa, **extra))
        return TicketResult(ticket_id=ticket.id, execucao=ex, status=self.status, areas=["entrega"],
                            resposta=RespostaUsuario(status=self.status, desfecho=desfecho_para(self.status),
                                                     mensagem="Mensagem.", proximos_passos=["Envie o pedido."],
                                                     avisos=["Aviso."]))


def montar(provedores=("anthropic",), indisponiveis=None, falha=None):
    trace = InMemoryTrace()
    carregados = []

    def carregar(p):
        carregados.append(p)
        if falha:
            raise falha
        return SimpleNamespace(handler=HandlerComTrace(trace), trace=trace, chamados=CHAMADOS)
    app = criar_web(CHAMADOS, list(provedores), carregar, trace, indisponiveis or {})
    return TestClient(app, base_url="http://localhost"), carregados, trace


def sistema_carregado(carregados_cliente):
    return None


# ---------- paginas e configuracao ----------
def test_pagina_inicial_e_html_e_nao_injeta_conteudo_via_innerhtml():
    c, _, _ = montar()
    r = c.get("/")
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    assert "Atendimento" in r.text
    assert "innerHTML" not in r.text            # texto do chamado/LLM e nao confiavel: so textContent


def test_config_lista_provedores_chamados_da_base_e_motivos_de_indisponibilidade():
    c, _, _ = montar(("openai", "anthropic"), indisponiveis={"voyage": "faltou chave"})
    d = c.get("/api/config").json()
    assert d["provedores"] == ["openai", "anthropic"] and d["indisponiveis"] == {"voyage": "faltou chave"}
    assert len(d["chamados"]) == 200 and set(d["chamados"][0]) == {"id", "produto", "resumo"}
    assert "classe" not in d["chamados"][0]      # o rotulo da base nao e exposto na interface


# ---------- atender ----------
def test_atender_texto_livre_devolve_resposta_e_trace_da_execucao():
    c, carregados, _ = montar()
    r = c.post("/api/atender", json={"texto": "Meu pedido nao chegou", "produto": "Mouse"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ticket_id"].startswith("WEB-") and d["status"] == "AGUARDANDO_CLIENTE" and d["areas"] == ["entrega"]
    assert d["resposta"]["mensagem"] == "Mensagem." and d["resposta"]["proximos_passos"] == ["Envie o pedido."]
    assert [e["etapa"] for e in d["trace"]] == ["ticket_recebido", "classificacao", "subagente", "status_final"]
    assert d["trace"][1]["tool_calls"][0]["name"] == "entrega"
    assert d["trace"][2]["chunks"][0]["texto"] == "<b>x</b>"
    assert carregados == ["anthropic"]


def test_atender_chamado_da_base_usa_os_dados_do_csv_e_exclui_o_proprio_registro():
    c, _, trace = montar()
    cham = CHAMADOS[3]
    r = c.post("/api/atender", json={"chamado": cham.id})
    assert r.status_code == 200 and r.json()["ticket_id"] == cham.id
    ticket, excluir = c.app.state.sistemas["anthropic"].handler.recebidos[0]
    assert (ticket.texto, ticket.produto, excluir) == (cham.texto, cham.produto, frozenset({cham.id}))


@pytest.mark.parametrize("corpo", [{}, {"texto": "a", "chamado": "R00001"}, {"texto": "   "}, {"texto": "x" * 5001},
                                   {"texto": "a", "extra": 1}])
def test_entrada_invalida_e_422(corpo):
    c, carregados, _ = montar()
    assert c.post("/api/atender", json=corpo).status_code == 422 and carregados == []


def test_chamado_inexistente_e_404_com_mensagem():
    c, _, _ = montar()
    r = c.post("/api/atender", json={"chamado": "R99999"})
    assert r.status_code == 404 and "R99999" in r.json()["detail"]


def test_provedor_e_obrigatorio_com_mais_de_um_e_precisa_estar_disponivel():
    c, carregados, _ = montar(("openai", "anthropic"))
    assert c.post("/api/atender", json={"texto": "oi"}).status_code == 422
    assert c.post("/api/atender", json={"texto": "oi", "provedor": "gemini"}).status_code == 422
    assert c.post("/api/atender", json={"texto": "oi", "provedor": "openai"}).status_code == 200
    assert carregados == ["openai"]


def test_sistema_e_carregado_uma_vez_por_provedor():
    c, carregados, _ = montar()
    c.post("/api/atender", json={"texto": "um"})
    c.post("/api/atender", json={"texto": "dois"})
    assert carregados == ["anthropic"]


def test_falha_de_configuracao_vira_503_com_a_mensagem():
    c, _, _ = montar(falha=ConfigurationError("faltou algo"))
    r = c.post("/api/atender", json={"texto": "oi"})
    assert r.status_code == 503 and "faltou algo" in r.json()["detail"]


# ---------- trace ----------
def test_trace_devolve_a_ultima_execucao_e_404_quando_nao_existe():
    c, _, _ = montar()
    ident = c.post("/api/atender", json={"texto": "oi"}).json()["ticket_id"]
    r = c.get(f"/api/trace/{ident}")
    assert r.status_code == 200 and len(r.json()) == 4
    assert c.get("/api/trace/nao-existe").status_code == 404


# ---------- protecao do servidor local ----------
def test_host_estranho_e_recusado_contra_dns_rebinding():
    c, _, _ = montar()
    assert c.get("/api/config", headers={"host": "evil.example.com"}).status_code == 403
    assert c.get("/api/config", headers={"host": "127.0.0.1:8000"}).status_code == 200


def test_origem_estranha_e_recusada_contra_post_de_outro_site():
    c, carregados, _ = montar()
    r = c.post("/api/atender", json={"texto": "oi"}, headers={"origin": "https://evil.example.com"})
    assert r.status_code == 403 and carregados == []
    ok = c.post("/api/atender", json={"texto": "oi"}, headers={"origin": "http://localhost:8000"})
    assert ok.status_code == 200


def test_corpo_que_nao_e_json_e_recusado():
    c, carregados, _ = montar()
    r = c.post("/api/atender", content="texto=oi", headers={"content-type": "text/plain"})
    assert r.status_code in (415, 422) and carregados == []
