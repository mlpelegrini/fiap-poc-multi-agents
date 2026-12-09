"""Verifica as políticas do IAM escritas no Terraform de infra/ (regra de 09/12/2026).

- Toda action é escrita por extenso: nenhuma com curinga ("*", "s3:*", "ec2:Describe*").
- NotAction / not_actions é proibido: concede tudo o que não está na lista.

Roda nos testes de unidade (tests/unit/test_politicas_iam.py) e, com credencial, valida os nomes das actions no
IAM Access Analyzer:

    python -m infra.verificar_politicas                    # só a regra do curinga
    python -m infra.verificar_politicas --access-analyzer  # + actions inexistentes (usa o perfil AWS atual)
"""
from __future__ import annotations

import json
import re

# subprocess só chama o AWS CLI com argumentos fixos.
import subprocess  # nosec B404
import sys
from pathlib import Path

_ATRIBUTO = re.compile(r"\b(actions|Action)\b\s*[=:]\s*")
_NEGACAO = re.compile(r"\b(not_actions|NotAction)\b")
_TEXTO = re.compile(r'"((?:[^"\\]|\\.)*)"')
_ACTION = re.compile(r"^(\*|[a-z0-9-]+:[A-Za-z0-9*]+)$")


class ProblemaDePolitica(Exception):
    pass


def _sem_comentarios(hcl: str) -> str:
    return "\n".join(re.sub(r'\s(#|//).*$', "", linha) for linha in hcl.splitlines())


def _expressao(texto: str, inicio: int) -> str:
    """Do início do valor até o fim da expressão (colchetes/parênteses balanceados ou o fim da linha)."""
    nivel, i = 0, inicio
    while i < len(texto):
        c = texto[i]
        if c == '"':
            fim = _TEXTO.match(texto, i)
            i = fim.end() if fim else i + 1
            continue
        if c in "[(":
            nivel += 1
        elif c in "])":
            nivel -= 1
            if nivel <= 0:
                return texto[inicio:i + 1]
        elif c in "\n,}" and nivel == 0:
            return texto[inicio:i]
        i += 1
    return texto[inicio:]


def actions_declaradas(hcl: str) -> list[str]:
    """Actions literais (sem interpolação) dos atributos actions/Action."""
    texto, achadas = _sem_comentarios(hcl), []
    for m in _ATRIBUTO.finditer(texto):
        for s in _TEXTO.findall(_expressao(texto, m.end())):
            if "${" not in s and _ACTION.match(s):
                achadas.append(s)
    return achadas


def problemas(hcl: str) -> list[str]:
    texto = _sem_comentarios(hcl)
    achados = [f'action com curinga: "{a}"' for a in actions_declaradas(texto) if "*" in a]
    achados += [f"{m.group(1)} é proibido" for m in _NEGACAO.finditer(texto)]
    return achados


def _arquivos(pasta: Path):
    return sorted(p for p in pasta.rglob("*.tf") if ".terraform" not in p.parts)


def verificar_pasta(pasta: Path) -> None:
    erros = [f"{p}: {a}" for p in _arquivos(pasta) for a in problemas(p.read_text(encoding="utf-8"))]
    if erros:
        raise ProblemaDePolitica("\n".join(erros))


def _todas_as_actions(pasta: Path) -> list[str]:
    acoes = {a for p in _arquivos(pasta) for a in actions_declaradas(p.read_text(encoding="utf-8"))}
    # ec2:${a} das criações (lista criacoes_ec2 do bootstrap)
    for p in _arquivos(pasta):
        m = re.search(r"criacoes_ec2\s*=\s*\[(.*?)\]", p.read_text(encoding="utf-8"), re.S)
        if m:
            acoes |= {f"ec2:{n}" for n in _TEXTO.findall(m.group(1))}
    return sorted(acoes)


def validar_no_access_analyzer(pasta: Path) -> list[str]:
    """Monta políticas sintéticas (só para validação, nunca aplicadas) e devolve os achados de erro/aviso."""
    acoes, achados = _todas_as_actions(pasta), []
    for i in range(0, len(acoes), 100):
        politica = {"Version": "2012-10-17",
                    "Statement": [{"Effect": "Allow", "Action": acoes[i:i + 100], "Resource": "*"}]}
        saida = subprocess.run(  # nosec B603 B607
            ["aws", "accessanalyzer", "validate-policy", "--policy-type", "IDENTITY_POLICY",
             "--policy-document", json.dumps(politica), "--output", "json"],
            capture_output=True, text=True, check=True)
        for f in json.loads(saida.stdout)["findings"]:
            # A política sintética usa Resource "*", então o aviso de PassRole com curinga não se aplica aqui
            # (as políticas reais restringem o ARN e iam:PassedToService).
            if f["issueCode"] == "PASS_ROLE_WITH_STAR_IN_RESOURCE":
                continue
            if f["findingType"] in ("ERROR", "SECURITY_WARNING") or f["issueCode"] == "UNDEFINED_ACTION":
                achados.append(f'{f["issueCode"]}: {f["findingDetails"]}')
    return achados


def main(argv: list[str]) -> int:
    pasta = Path(__file__).resolve().parent
    try:
        verificar_pasta(pasta)
    except ProblemaDePolitica as e:
        print(e, file=sys.stderr)
        return 1
    print(f"OK: {len(_todas_as_actions(pasta))} actions por extenso, nenhuma com curinga.")
    if "--access-analyzer" in argv:
        achados = validar_no_access_analyzer(pasta)
        for a in achados:
            print(a, file=sys.stderr)
        if achados:
            return 1
        print("OK: todas as actions existem (IAM Access Analyzer).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
