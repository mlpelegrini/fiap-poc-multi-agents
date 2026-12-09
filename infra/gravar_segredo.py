"""Grava o segredo da aplicação (quantum-<amb>-app, criado vazio pelo bootstrap) a partir do .env local.

    aws sso login --profile fiap-amai
    AWS_PROFILE=fiap-amai python -m infra.gravar_segredo staging            # lê o .env da raiz
    AWS_PROFILE=fiap-amai python -m infra.gravar_segredo prod --env .env.prod

- Chaves gravadas: ANTHROPIC_API_KEY, VOYAGE_API_KEY, OPERADOR_USUARIO, OPERADOR_SENHA, SESSAO_SEGREDO e
  API_ATENDER_TOKEN. SESSAO_SEGREDO e API_ATENDER_TOKEN são geradas se faltarem no .env.
- Nenhum valor aparece na tela nem na linha de comando: o JSON vai para um arquivo temporário só do usuário, o
  AWS CLI lê o arquivo (file://) e o arquivo é apagado em seguida.
- Para ler o token da API depois (front, testes):
  aws secretsmanager get-secret-value --secret-id quantum-staging-app --query SecretString --output text
"""
from __future__ import annotations

import json
import os
import secrets

# subprocess só chama o AWS CLI com argumentos fixos.
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

AMBIENTES = ("staging", "prod")
CHAVES = ("ANTHROPIC_API_KEY", "VOYAGE_API_KEY", "OPERADOR_USUARIO", "OPERADOR_SENHA", "SESSAO_SEGREDO",
          "API_ATENDER_TOKEN")
GERAVEIS = ("SESSAO_SEGREDO", "API_ATENDER_TOKEN")
MINIMOS = {"OPERADOR_SENHA": 8, "SESSAO_SEGREDO": 16, "API_ATENDER_TOKEN": 32}


class ErroSegredo(Exception):
    pass


def ler_env(caminho: Path) -> dict[str, str]:
    valores = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        chave = chave.removeprefix("export ").strip()
        valor = valor.strip()
        if valor[:1] in {'"', "'"} and valor[-1:] == valor[:1] and len(valor) >= 2:
            valor = valor[1:-1]
        else:
            valor = valor.split(" #", 1)[0].strip()
        valores[chave] = valor
    return valores


def montar_segredo(env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    segredo, geradas, problemas = {}, [], []
    for chave in CHAVES:
        valor = (env.get(chave) or "").strip()
        if not valor and chave in GERAVEIS:
            valor, _ = secrets.token_urlsafe(32), geradas.append(chave)
        if not valor:
            problemas.append(f"{chave} ausente")
        elif len(valor) < MINIMOS.get(chave, 1):
            problemas.append(f"{chave} curta demais (mínimo {MINIMOS[chave]} caracteres)")
        segredo[chave] = valor
    if problemas:
        raise ErroSegredo("; ".join(problemas) + ". Ajuste o .env (os valores não são mostrados).")
    return segredo, geradas


def gravar(ambiente: str, segredo: dict[str, str]) -> None:
    if ambiente not in AMBIENTES:
        raise ErroSegredo(f"ambiente precisa ser um de {AMBIENTES}")
    descritor, caminho = tempfile.mkstemp(prefix="segredo-", suffix=".json")   # 0600, só do usuário
    try:
        with os.fdopen(descritor, "w", encoding="utf-8") as f:
            json.dump(segredo, f)
        r = subprocess.run(  # nosec B603 B607
            ["aws", "secretsmanager", "put-secret-value", "--secret-id", f"quantum-{ambiente}-app",
             "--secret-string", f"file://{caminho}", "--query", "VersionId", "--output", "text"],
            capture_output=True, text=True)
        if r.returncode != 0:
            raise ErroSegredo(f"o AWS CLI recusou a gravação: {r.stderr.strip()}")
    finally:
        Path(caminho).unlink(missing_ok=True)


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in AMBIENTES:
        print(__doc__, file=sys.stderr)
        return 2
    arquivo = Path(argv[argv.index("--env") + 1]) if "--env" in argv else Path(__file__).resolve().parents[1] / ".env"
    try:
        segredo, geradas = montar_segredo(ler_env(arquivo))
        gravar(argv[0], segredo)
    except (ErroSegredo, OSError) as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1
    print(f"Segredo quantum-{argv[0]}-app gravado com as chaves: {', '.join(CHAVES)}.")
    if geradas:
        print(f"Geradas agora (não estavam no .env): {', '.join(geradas)}. Para ler: aws secretsmanager "
              f"get-secret-value --secret-id quantum-{argv[0]}-app --query SecretString --output text")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
