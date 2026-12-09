"""Anthropic sem chave (Workload Identity Federation): configuracao, token OIDC do GitHub e montagem do cliente."""
import httpx
import pytest
from anthropic import WorkloadIdentityCredentials

from src.adapters.anthropic_federacao import (
    AUDIENCIA,
    credenciais_federadas,
    federacao_configurada,
    problemas_da_federacao,
    token_do_github,
)
from src.bootstrap import Config, criar_llm, provedores_com_chave
from src.domain.errors import ConfigurationError

IDS = {"ANTHROPIC_FEDERATION_RULE_ID": "fdrl_x", "ANTHROPIC_ORGANIZATION_ID": "00000000-0000-0000-0000-000000000000",
       "ANTHROPIC_SERVICE_ACCOUNT_ID": "svac_x", "ANTHROPIC_WORKSPACE_ID": "wrkspc_x"}
GITHUB = {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://gh.example/token?api-version=2.0",
          "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "bearer-curto"}
BASE = {"LLM_PROVIDER": "anthropic", "ANTHROPIC_LLM_MODEL": "m", "VOYAGE_EMBEDDING_MODEL": "e", "VOYAGE_API_KEY": "v"}


def test_so_conta_como_configurada_com_os_ids():
    assert not federacao_configurada({}) and federacao_configurada(IDS)
    assert provedores_com_chave(IDS) == ["anthropic"]


def test_problemas_apontam_o_que_falta_sem_token_e_pela_metade():
    assert problemas_da_federacao({**IDS, **GITHUB}) == []
    assert problemas_da_federacao({**IDS, "ANTHROPIC_IDENTITY_TOKEN_FILE": "/tmp/jwt"}) == []
    sem_token = problemas_da_federacao(IDS)
    assert len(sem_token) == 1 and "id-token: write" in sem_token[0]
    metade = problemas_da_federacao({"ANTHROPIC_FEDERATION_RULE_ID": "fdrl_x", **GITHUB})
    assert any("ANTHROPIC_ORGANIZATION_ID" in p for p in metade)


def test_token_do_github_pede_audiencia_da_anthropic_e_um_jwt_novo_a_cada_chamada():
    pedidos = []

    def responder(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        return httpx.Response(200, json={"value": f"jwt-{len(pedidos)}"})
    obter = token_do_github(GITHUB, httpx.Client(transport=httpx.MockTransport(responder)))
    assert (obter(), obter()) == ("jwt-1", "jwt-2")
    assert pedidos[0].url.params["audience"] == AUDIENCIA and pedidos[0].url.params["api-version"] == "2.0"
    assert pedidos[0].headers["Authorization"] == "Bearer bearer-curto"


def test_falha_do_github_vira_erro_de_configuracao_claro():
    obter = token_do_github(GITHUB, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403))))
    with pytest.raises(ConfigurationError, match="token OIDC"):
        obter()


def test_credenciais_federadas_levam_os_ids():
    c = credenciais_federadas({**IDS, **GITHUB})
    assert isinstance(c, WorkloadIdentityCredentials)
    with pytest.raises(ConfigurationError):
        credenciais_federadas(IDS)


def test_config_aceita_federacao_sem_chave_e_guarda_so_os_ids():
    cfg = Config.from_env({**BASE, **IDS, **GITHUB})
    assert cfg.anthropic_api_key is None and cfg.anthropic_federacao == IDS
    assert "bearer-curto" not in repr(cfg)


def test_config_sem_chave_nem_federacao_explica_as_duas_opcoes():
    with pytest.raises(ConfigurationError, match="ANTHROPIC_FEDERATION_RULE_ID"):
        Config.from_env(BASE)


def test_federacao_prevalece_sobre_chave_que_sobrou_no_ambiente(monkeypatch):
    for k, v in GITHUB.items():
        monkeypatch.setenv(k, v)
    cfg = Config.from_env({**BASE, **IDS, **GITHUB, "ANTHROPIC_API_KEY": "sk-velha"})
    llm = criar_llm(cfg)
    assert llm._client.api_key is None        # o cliente usa as credenciais federadas, nunca a chave velha
