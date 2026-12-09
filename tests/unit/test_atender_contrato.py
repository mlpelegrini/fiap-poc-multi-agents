"""Fase 3 (etapa 2b): contrato atender(texto, categoria) do template, como fachada fina sobre o TicketHandlerPort.
A fachada (agente/atender.py) e a rota /api/atender usam a mesma funcao; nenhuma das duas tem logica de negocio."""
import pytest
from fastapi.testclient import TestClient

from src.adapters.atender import MAX_TEXTO, atender, categoria_das_areas
from src.adapters.web.quantum import criar_app_quantum
from src.domain.resposta import RespostaUsuario, desfecho_para
from src.domain.status import TicketStatus as S
from src.ports.ticket_handler import TicketResult
from tests.fakes.servico import servico_fake
from tests.unit.test_enviar_mensagem import AgenteFake

TOKEN = "t" * 40
VERSOES = {"provedor": "anthropic", "modelo": "claude-teste", "embeddings": "voyage-teste"}


class HandlerFake:
    """TicketHandlerPort de teste: registra o chamado recebido e devolve um resultado fixo."""

    def __init__(self, status=S.AGUARDANDO_CLIENTE, areas=("entrega",)):
        self.recebidos = []
        self._status, self._areas = status, list(areas)

    def handle(self, ticket, excluir_ids=frozenset()):
        self.recebidos.append(ticket)
        resposta = RespostaUsuario(status=self._status, desfecho=desfecho_para(self._status),
                                   mensagem="Envie o número do pedido.", proximos_passos=["Informe o pedido."],
                                   avisos=["Falta o número do pedido."], fontes=["R00001", "pol-ent-02#2-1-prazo"])
        return TicketResult(ticket_id=ticket.id, execucao="exec-1", status=self._status, areas=self._areas,
                            resposta=resposta)


# ---------- fachada ----------
def test_atender_devolve_o_contrato_do_template_mais_status_areas_e_versoes():
    h = HandlerFake()
    r = atender(h, "Meu pedido não chegou", "entrega", VERSOES)
    assert r["resposta"] == "Envie o número do pedido." and r["categoria"] == "entrega"
    assert r["status"] == "AGUARDANDO_CLIENTE" and r["areas"] == ["entrega"] and r["execucao"] == "exec-1"
    assert r["proximos_passos"] == ["Informe o pedido."] and r["avisos"] == ["Falta o número do pedido."]
    assert r["fontes"] == ["R00001", "pol-ent-02#2-1-prazo"] and r["versoes"] == VERSOES
    assert r["categoria_informada"] == "entrega"


def test_categoria_informada_vira_dado_do_chamado_e_cada_chamado_tem_id_proprio():
    h = HandlerFake()
    atender(h, "texto um", "entrega", VERSOES)
    atender(h, "texto dois", None, VERSOES)
    a, b = h.recebidos
    assert a.texto == "texto um" and a.categoria_informada == "entrega" and b.categoria_informada is None
    assert a.id != b.id and a.id.startswith("API-")


@pytest.mark.parametrize("areas,esperada", [
    (["entrega"], "entrega"), (["defeito"], "divergente_defeito"), (["divergente", "entrega"], "divergente_defeito"),
    (["artigo_proibido"], "artigo_proibido"), (["devolucao_ressarcimento"], "devolucao_ressarcimento"), ([], "outros"),
])
def test_categoria_decidida_vem_da_primeira_area_acionada(areas, esperada):
    assert categoria_das_areas(areas) == esperada


def test_erro_do_fluxo_e_devolvido_explicito_nunca_resposta_inventada():
    r = atender(HandlerFake(status=S.ERRO, areas=()), "texto", None, VERSOES)
    assert r["status"] == "ERRO" and r["categoria"] == "outros"


@pytest.mark.parametrize("texto", ["", "   ", "x" * (MAX_TEXTO + 1)])
def test_texto_vazio_ou_longo_demais_e_recusado_antes_do_llm(texto):
    h = HandlerFake()
    with pytest.raises(ValueError):
        atender(h, texto, None, VERSOES)
    assert h.recebidos == []


# ---------- rota /api/atender ----------
def cliente(token=TOKEN, handler=None):
    s = servico_fake(AgenteFake())
    s.sistema = type("Sistema", (), {"handler": handler or HandlerFake()})()
    s.versoes = VERSOES
    app = criar_app_quantum(s, "segredo-de-teste-123456", api_token=token)
    return TestClient(app, base_url="http://localhost")


def test_api_atender_com_token_devolve_o_contrato_sem_cache():
    r = cliente().post("/api/atender", json={"texto": "Meu pedido não chegou", "categoria": "entrega"},
                       headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and r.json()["categoria"] == "entrega" and r.json()["versoes"] == VERSOES
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("cabecalho", [None, "Bearer errado", f"Basic {TOKEN}", f"Bearer {TOKEN}x"])
def test_api_atender_sem_token_valido_e_401_e_nao_chama_o_agente(cabecalho):
    h = HandlerFake()
    headers = {"Authorization": cabecalho} if cabecalho else {}
    r = cliente(handler=h).post("/api/atender", json={"texto": "oi"}, headers=headers)
    assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer" and h.recebidos == []


def test_api_atender_sem_token_configurado_fica_indisponivel():
    r = cliente(token=None).post("/api/atender", json={"texto": "oi"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 503


@pytest.mark.parametrize("corpo", [{}, {"texto": ""}, {"texto": "x" * (MAX_TEXTO + 1)}, {"texto": 3}])
def test_api_atender_corpo_invalido_e_422(corpo):
    r = cliente().post("/api/atender", json=corpo, headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 422


def test_api_nao_exige_origem_mas_continua_exigindo_host_permitido():
    # cliente de servidor (Streamlit, curl) nao manda Origin; a autenticacao e o token, nao um cookie (sem CSRF)
    c = cliente()
    ok = c.post("/api/atender", json={"texto": "oi"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code == 200
    fora = c.post("/api/atender", json={"texto": "oi"},
                  headers={"Authorization": f"Bearer {TOKEN}", "Host": "evil.example.com"})
    assert fora.status_code == 403


def test_rotas_de_cookie_continuam_exigindo_origem():
    r = cliente().post("/help/entrar", data={"cliente_id": "C1"})
    assert r.status_code == 403
