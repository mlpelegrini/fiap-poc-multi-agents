"""infra/publicar_segredo.py: monta o JSON do segredo quantum-<amb>-app a partir das variáveis de ambiente (secrets
do GitHub), sem nunca mostrar valores, e grava pelo AWS CLI só quando a versão muda."""
import json
import os

import pytest

from infra import publicar_segredo as ps
from infra.publicar_segredo import CHAVES, ErroSegredo, main, montar_segredo, publicar, versao

COMPLETO = {
    "ANTHROPIC_API_KEY": "a" * 40, "VOYAGE_API_KEY": "v" * 40, "OPERADOR_USUARIO": "operador",
    "OPERADOR_SENHA": "s" * 12, "SESSAO_SEGREDO": "x" * 32, "API_ATENDER_TOKEN": "t" * 40,
}


class _AwsFalso:
    """Simula o AWS CLI: guarda o que foi gravado e a tag de versão."""

    def __init__(self, tag=""):
        self.tag, self.gravado, self.comandos = tag, None, []

    def __call__(self, cmd, **kw):
        self.comandos.append(cmd)
        saida = ""
        if cmd[2] == "describe-secret":
            saida = json.dumps([{"Key": "versao", "Value": self.tag}] if self.tag else None)
        elif cmd[2] == "put-secret-value":
            caminho = cmd[cmd.index("--secret-string") + 1].removeprefix("file://")
            self.gravado, self.arquivo = json.loads(open(caminho, encoding="utf-8").read()), caminho
            saida = "v1"
        elif cmd[2] == "tag-resource":
            self.tag = cmd[-1].split("Value=", 1)[1]

        class R:
            returncode, stdout, stderr = 0, saida, ""
        return R()


def test_monta_so_as_chaves_da_aplicacao():
    assert set(montar_segredo({**COMPLETO, "OUTRA": "nao-vai"})) == set(CHAVES)


@pytest.mark.parametrize("chave, valor", [
    ("ANTHROPIC_API_KEY", ""), ("VOYAGE_API_KEY", ""), ("SESSAO_SEGREDO", ""), ("API_ATENDER_TOKEN", ""),
    ("OPERADOR_SENHA", "abc12"), ("API_ATENDER_TOKEN", "t" * 10), ("SESSAO_SEGREDO", "s" * 8),
])
def test_ausente_ou_fraco_falha_sem_ecoar_e_sem_gerar(chave, valor):
    with pytest.raises(ErroSegredo) as e:
        montar_segredo({**COMPLETO, chave: valor})
    assert chave in str(e.value) and (not valor or valor not in str(e.value))


def test_versao_e_estavel_e_muda_com_qualquer_valor():
    assert versao(COMPLETO) == versao(dict(reversed(list(COMPLETO.items()))))
    assert versao(COMPLETO) != versao({**COMPLETO, "ANTHROPIC_API_KEY": "b" * 40})
    assert len(versao(COMPLETO)) == 16


def test_publica_por_arquivo_apaga_o_arquivo_e_marca_a_versao(monkeypatch):
    aws = _AwsFalso()
    monkeypatch.setattr(ps.subprocess, "run", aws)
    atual, gravou = publicar("staging", COMPLETO)
    assert gravou and aws.gravado == COMPLETO and aws.tag == atual
    assert all(cmd[4] == "quantum-staging-app" for cmd in aws.comandos)
    assert all(v not in " ".join(cmd) for cmd in aws.comandos for v in COMPLETO.values())  # nunca na linha de comando
    assert not os.path.exists(aws.arquivo)


def test_nao_grava_de_novo_se_a_versao_nao_mudou(monkeypatch):
    aws = _AwsFalso(tag=versao(COMPLETO))
    monkeypatch.setattr(ps.subprocess, "run", aws)
    assert publicar("staging", COMPLETO) == (versao(COMPLETO), False)
    assert [c[2] for c in aws.comandos] == ["describe-secret"]


def test_ambiente_invalido_falha():
    with pytest.raises(ErroSegredo):
        publicar("dev", COMPLETO)


def test_main_escreve_a_versao_no_github_output_e_nao_mostra_valores(monkeypatch, tmp_path, capsys):
    saida = tmp_path / "out"
    monkeypatch.setattr(ps.subprocess, "run", _AwsFalso())
    monkeypatch.setattr(ps.os, "environ", {**COMPLETO, "GITHUB_OUTPUT": str(saida)})
    assert main(["prod"]) == 0
    assert saida.read_text(encoding="utf-8") == f"versao={versao(COMPLETO)}\n"
    texto = capsys.readouterr()
    assert all(v not in texto.out + texto.err for v in COMPLETO.values())


def test_main_falha_com_secret_faltando(monkeypatch, capsys):
    monkeypatch.setattr(ps.os, "environ", {k: v for k, v in COMPLETO.items() if k != "VOYAGE_API_KEY"})
    assert main(["staging"]) == 1
    assert "VOYAGE_API_KEY ausente" in capsys.readouterr().err
