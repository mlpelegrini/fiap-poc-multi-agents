"""Fase 3 (etapa 1): o que o servico precisa para rodar em container atras de load balancer.
Bind e porta configuraveis, provedor explicito fora do ambiente local, sondas de saude e encerramento no SIGTERM."""
import signal

import pytest
from fastapi.testclient import TestClient

from src.adapters.sse import ENCERRANDO
from src.adapters.web.quantum import criar_app_quantum
from src.bootstrap import ParametrosServidor, ServidorComEncerramento, parametros_servidor, resolver_provedor
from src.domain.errors import ConfigurationError
from tests.fakes.servico import servico_fake
from tests.unit.test_enviar_mensagem import AgenteFake

OPEN = {"OPENAI_API_KEY": "sk-o"}
ANT = {"ANTHROPIC_API_KEY": "sk-a", "VOYAGE_API_KEY": "pa-v"}


def nao_deve_perguntar(opcoes):
    raise AssertionError("em container nao ha menu interativo")


# ---------- bind, porta e proxy ----------
def test_sem_variaveis_o_servidor_continua_local_como_antes():
    assert parametros_servidor({}, porta_padrao=8000) == ParametrosServidor(
        host="127.0.0.1", porta=8000, forwarded_allow_ips="127.0.0.1")


def test_host_porta_e_proxies_confiaveis_vem_do_ambiente():
    p = parametros_servidor({"HOST": "0.0.0.0", "PORT": "8080", "FORWARDED_ALLOW_IPS": "10.0.0.0/16"},
                            porta_padrao=8000)
    assert p == ParametrosServidor(host="0.0.0.0", porta=8080, forwarded_allow_ips="10.0.0.0/16")


@pytest.mark.parametrize("porta", ["abc", "0", "70000", "-1"])
def test_porta_invalida_e_erro_claro(porta):
    with pytest.raises(ConfigurationError, match="PORT"):
        parametros_servidor({"PORT": porta}, porta_padrao=8000)


# ---------- provedor explicito fora do ambiente local ----------
@pytest.mark.parametrize("ambiente", ["staging", "prod", "PROD "])
@pytest.mark.parametrize("chaves", [OPEN, ANT, {**OPEN, **ANT}])
def test_em_ambiente_de_nuvem_llm_provider_e_obrigatorio_e_nunca_abre_menu(ambiente, chaves):
    with pytest.raises(ConfigurationError, match="LLM_PROVIDER"):
        resolver_provedor({**chaves, "AMBIENTE": ambiente}, nao_deve_perguntar)


def test_em_ambiente_de_nuvem_com_provedor_explicito_segue_normalmente():
    env = {**OPEN, **ANT, "AMBIENTE": "prod", "LLM_PROVIDER": "anthropic"}
    assert resolver_provedor(env, nao_deve_perguntar) == env


@pytest.mark.parametrize("ambiente", ["", "local", "dev"])
def test_no_ambiente_local_o_comportamento_atual_nao_muda(ambiente):
    env = {**OPEN, "AMBIENTE": ambiente}
    assert resolver_provedor(env, nao_deve_perguntar) == env


# ---------- sondas de saude ----------
def app_com(prontidao):
    return criar_app_quantum(servico_fake(AgenteFake()), "segredo-de-teste-123456", prontidao=prontidao)


def test_liveness_responde_mesmo_com_o_host_do_ip_da_task():
    """O health check do ALB chega com Host = IP da task, que nao esta na lista de hosts permitidos."""
    c = TestClient(app_com(lambda: True), base_url="http://10.0.3.17:8080")
    r = c.get("/health/live")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert r.headers["cache-control"] == "no-store"


def test_readiness_reflete_a_verificacao_e_nao_expoe_detalhes():
    c = TestClient(app_com(lambda: False), base_url="http://10.0.3.17:8080")
    r = c.get("/health/ready")
    assert r.status_code == 503 and r.json() == {"status": "indisponivel"}
    c = TestClient(app_com(lambda: True), base_url="http://10.0.3.17:8080")
    assert c.get("/health/ready").json() == {"status": "pronto"}


def test_readiness_com_excecao_na_verificacao_e_indisponivel_sem_vazar_a_mensagem():
    def falha():
        raise RuntimeError("senha=segredo no DSN")
    r = TestClient(app_com(falha), base_url="http://10.0.3.17:8080").get("/health/ready")
    assert r.status_code == 503 and "segredo" not in r.text


def test_excecao_de_host_vale_so_para_as_sondas():
    c = TestClient(app_com(lambda: True), base_url="http://10.0.3.17:8080", follow_redirects=False)
    assert c.get("/help").status_code == 403
    assert c.post("/health/live").status_code in (403, 405)


# ---------- encerramento gracioso ----------
@pytest.mark.parametrize("sinal", [signal.SIGTERM, signal.SIGINT])
def test_sigterm_do_ecs_encerra_os_fluxos_sse_abertos(sinal):
    import uvicorn

    ENCERRANDO.clear()
    servidor = ServidorComEncerramento(uvicorn.Config(app_com(lambda: True)))
    try:
        servidor.handle_exit(sinal, None)
        assert ENCERRANDO.is_set() and servidor.should_exit
    finally:
        ENCERRANDO.clear()


# ---------- prontidao do banco (SQLite local) ----------
def test_banco_acessivel_so_com_o_schema_migrado_e_sem_criar_arquivo(tmp_path):
    from src.adapters.sqlite_db import banco_acessivel, migrar

    db = tmp_path / "q.db"
    assert banco_acessivel(db) is False and not db.exists()
    migrar(db)
    assert banco_acessivel(db) is True
