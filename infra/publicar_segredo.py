"""Publica o segredo da aplicação (quantum-<amb>-app, criado vazio pelo bootstrap) a partir dos secrets do GitHub.

Roda no deploy (implantar.yml), com os valores nas variáveis de ambiente do job, vindos dos secrets do GitHub
(ADR 016). Não depende de nenhum arquivo local:

    python -m infra.publicar_segredo staging

- Chaves: ANTHROPIC_API_KEY, VOYAGE_API_KEY, OPERADOR_USUARIO, OPERADOR_SENHA, SESSAO_SEGREDO e API_ATENDER_TOKEN.
  Todas obrigatórias: nada é gerado aqui, senão cada deploy trocaria a sessão e o token da API.
- Versão = 16 primeiros hex do SHA-256 do JSON. Fica na tag "versao" do segredo; se não mudou, não grava de novo.
  A versão vai para a task definition (SEGREDO_VERSAO): quando o segredo muda, as tasks são trocadas e leem o novo.
- Nenhum valor aparece no log nem na linha de comando: o JSON vai para um arquivo temporário só do usuário, o AWS CLI
  lê o arquivo (file://) e o arquivo é apagado em seguida. A esteira grava, mas não lê o segredo de volta.
"""
from __future__ import annotations

import hashlib
import json
import os

# subprocess só chama o AWS CLI com argumentos fixos.
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

AMBIENTES = ("staging", "prod")
CHAVES = ("ANTHROPIC_API_KEY", "VOYAGE_API_KEY", "OPERADOR_USUARIO", "OPERADOR_SENHA", "SESSAO_SEGREDO",
          "API_ATENDER_TOKEN")
MINIMOS = {"OPERADOR_SENHA": 8, "SESSAO_SEGREDO": 16, "API_ATENDER_TOKEN": 32}
TAG = "versao"


class ErroSegredo(Exception):
    pass


def montar_segredo(env: dict[str, str]) -> dict[str, str]:
    segredo, problemas = {}, []
    for chave in CHAVES:
        valor = (env.get(chave) or "").strip()
        if not valor:
            problemas.append(f"{chave} ausente")
        elif len(valor) < MINIMOS.get(chave, 1):
            problemas.append(f"{chave} curta demais (mínimo {MINIMOS[chave]} caracteres)")
        segredo[chave] = valor
    if problemas:
        raise ErroSegredo("; ".join(problemas) + ". Ajuste os secrets do GitHub (os valores não são mostrados).")
    return segredo


def versao(segredo: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(segredo, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _aws(*args: str) -> str:
    r = subprocess.run(["aws", *args], capture_output=True, text=True)  # nosec B603 B607
    if r.returncode != 0:
        raise ErroSegredo(f"o AWS CLI recusou '{' '.join(args[:2])}': {r.stderr.strip()}")
    return r.stdout.strip()


def versao_publicada(nome: str) -> str:
    tags = json.loads(_aws("secretsmanager", "describe-secret", "--secret-id", nome, "--query", "Tags",
                           "--output", "json") or "null") or []
    return next((t["Value"] for t in tags if t.get("Key") == TAG), "")


def publicar(ambiente: str, segredo: dict[str, str]) -> tuple[str, bool]:
    """Grava se mudou. Devolve (versao, gravou)."""
    if ambiente not in AMBIENTES:
        raise ErroSegredo(f"ambiente precisa ser um de {AMBIENTES}")
    nome, atual = f"quantum-{ambiente}-app", versao(segredo)
    if versao_publicada(nome) == atual:
        return atual, False
    descritor, caminho = tempfile.mkstemp(prefix="segredo-", suffix=".json")   # 0600, só do usuário
    try:
        with os.fdopen(descritor, "w", encoding="utf-8") as f:
            json.dump(segredo, f)
        _aws("secretsmanager", "put-secret-value", "--secret-id", nome, "--secret-string", f"file://{caminho}",
             "--query", "VersionId", "--output", "text")
    finally:
        Path(caminho).unlink(missing_ok=True)
    _aws("secretsmanager", "tag-resource", "--secret-id", nome, "--tags", f"Key={TAG},Value={atual}")
    return atual, True


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] not in AMBIENTES:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        atual, gravou = publicar(argv[0], montar_segredo(dict(os.environ)))
    except ErroSegredo as e:
        print(f"Erro: {e}", file=sys.stderr)
        return 1
    print(f"Segredo quantum-{argv[0]}-app {'publicado' if gravou else 'inalterado'} (versão {atual}).")
    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write(f"versao={atual}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
