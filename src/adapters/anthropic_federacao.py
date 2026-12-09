"""Credenciais da Anthropic sem chave: Workload Identity Federation (WIF).

O workload apresenta um token OIDC de curta duracao (no GitHub Actions, emitido pelo proprio GitHub para este
repositorio e este workflow) e o SDK troca por um token de acesso temporario da API. Nenhum `sk-ant-...` fica
guardado. A regra de federacao no Console da Anthropic decide QUAIS execucoes podem fazer a troca.

Configuracao (nenhum valor e segredo; no CI vem de variables do GitHub):
  ANTHROPIC_FEDERATION_RULE_ID  fdrl_...   (obrigatoria)
  ANTHROPIC_ORGANIZATION_ID     UUID       (obrigatoria)
  ANTHROPIC_SERVICE_ACCOUNT_ID  svac_...   (opcional)
  ANTHROPIC_WORKSPACE_ID        wrkspc_... (opcional; obrigatoria se a regra cobre varios workspaces)
Origem do token OIDC, nesta ordem:
  ANTHROPIC_IDENTITY_TOKEN_FILE                   arquivo com o JWT (relido a cada troca)
  ACTIONS_ID_TOKEN_REQUEST_URL/_TOKEN (GitHub)    pedido direto ao GitHub, um JWT novo a cada troca: execucoes
                                                  longas nao dependem de renovar arquivo (o JWT vale ~5 min)
"""
from collections.abc import Callable, Mapping

import httpx
from anthropic import IdentityTokenFile, WorkloadIdentityCredentials

from src.domain.errors import ConfigurationError

AUDIENCIA = "https://api.anthropic.com"
OBRIGATORIAS = ("ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID")


def federacao_configurada(env: Mapping[str, str]) -> bool:
    return any((env.get(v) or "").strip() for v in OBRIGATORIAS)


def problemas_da_federacao(env: Mapping[str, str]) -> list[str]:
    """Vazio = pronta para uso. So faz sentido chamar quando `federacao_configurada(env)`."""
    faltam = [v for v in OBRIGATORIAS if not (env.get(v) or "").strip()]
    out = [f"{v} não definida (federação da Anthropic configurada pela metade)" for v in faltam]
    tem_arquivo = bool((env.get("ANTHROPIC_IDENTITY_TOKEN_FILE") or "").strip())
    tem_github = bool(env.get("ACTIONS_ID_TOKEN_REQUEST_URL") and env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"))
    if not (tem_arquivo or tem_github):
        out.append("federação da Anthropic sem token de identidade: defina ANTHROPIC_IDENTITY_TOKEN_FILE ou rode "
                   "no GitHub Actions com 'permissions: id-token: write' (PR de fork não recebe esse token)")
    return out


def token_do_github(env: Mapping[str, str], cliente: httpx.Client | None = None) -> Callable[[], str]:
    """Provedor de token: pede ao GitHub um JWT OIDC com audiencia da Anthropic a cada chamada."""
    url, bearer = env["ACTIONS_ID_TOKEN_REQUEST_URL"], env["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]

    def obter() -> str:
        http = cliente or httpx.Client(timeout=10)
        try:
            # mescla: a URL do GitHub ja traz ?api-version=...; params= sozinho a descartaria
            alvo = httpx.URL(url).copy_merge_params({"audience": AUDIENCIA})
            r = http.get(alvo, headers={"Authorization": f"Bearer {bearer}"})
            r.raise_for_status()
            valor = r.json().get("value")
        except (httpx.HTTPError, ValueError) as e:
            raise ConfigurationError(f"não foi possível obter o token OIDC do GitHub: {e}") from e
        finally:
            if cliente is None:
                http.close()
        if not valor:
            raise ConfigurationError("o GitHub não devolveu o token OIDC (campo 'value' ausente)")
        return valor
    return obter


def credenciais_federadas(env: Mapping[str, str]) -> WorkloadIdentityCredentials:
    problemas = problemas_da_federacao(env)
    if problemas:
        raise ConfigurationError("; ".join(problemas))
    arquivo = (env.get("ANTHROPIC_IDENTITY_TOKEN_FILE") or "").strip()
    provedor = IdentityTokenFile(arquivo) if arquivo else token_do_github(env)
    return WorkloadIdentityCredentials(
        identity_token_provider=provedor,
        federation_rule_id=env["ANTHROPIC_FEDERATION_RULE_ID"].strip(),
        organization_id=env["ANTHROPIC_ORGANIZATION_ID"].strip(),
        service_account_id=(env.get("ANTHROPIC_SERVICE_ACCOUNT_ID") or "").strip() or None,
        workspace_id=(env.get("ANTHROPIC_WORKSPACE_ID") or "").strip() or None,
    )
