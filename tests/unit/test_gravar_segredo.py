"""infra/gravar_segredo.py: monta o JSON do segredo quantum-<amb>-app a partir do .env local, sem nunca mostrar
valores, e grava pelo AWS CLI."""
import json

import pytest

from infra.gravar_segredo import CHAVES, ErroSegredo, gravar, ler_env, montar_segredo

COMPLETO = {
    "ANTHROPIC_API_KEY": "a" * 40, "VOYAGE_API_KEY": "v" * 40, "OPERADOR_USUARIO": "operador",
    "OPERADOR_SENHA": "s" * 12, "SESSAO_SEGREDO": "x" * 32, "API_ATENDER_TOKEN": "t" * 40,
}


def test_ler_env_entende_aspas_comentarios_e_linhas_vazias(tmp_path):
    f = tmp_path / ".env"
    f.write_text('# comentario\n\nA=1\nB="dois"\nC=\'tres\'\nexport D=4\nE=\nF=x # nota\n', encoding="utf-8")
    assert ler_env(f) == {"A": "1", "B": "dois", "C": "tres", "D": "4", "E": "", "F": "x"}


def test_monta_so_as_chaves_da_aplicacao():
    segredo, geradas = montar_segredo({**COMPLETO, "OPENAI_API_KEY": "nao-vai"})
    assert set(segredo) == set(CHAVES) and geradas == []


def test_gera_sessao_e_token_da_api_quando_ausentes():
    base = {k: v for k, v in COMPLETO.items() if k not in ("SESSAO_SEGREDO", "API_ATENDER_TOKEN")}
    segredo, geradas = montar_segredo(base)
    assert sorted(geradas) == ["API_ATENDER_TOKEN", "SESSAO_SEGREDO"]
    assert len(segredo["API_ATENDER_TOKEN"]) >= 32 and len(segredo["SESSAO_SEGREDO"]) >= 32


@pytest.mark.parametrize("chave, valor, trecho", [
    ("ANTHROPIC_API_KEY", "", "ANTHROPIC_API_KEY"),
    ("VOYAGE_API_KEY", "", "VOYAGE_API_KEY"),
    ("OPERADOR_SENHA", "abc12", "OPERADOR_SENHA"),
    ("API_ATENDER_TOKEN", "t" * 10, "API_ATENDER_TOKEN"),
    ("SESSAO_SEGREDO", "s" * 8, "SESSAO_SEGREDO"),
])
def test_valores_ausentes_ou_fracos_falham_sem_ecoar_o_valor(chave, valor, trecho):
    with pytest.raises(ErroSegredo) as e:
        montar_segredo({**COMPLETO, chave: valor})
    assert trecho in str(e.value) and (not valor or valor not in str(e.value))


def test_gravar_chama_o_cli_por_arquivo_e_apaga_o_arquivo(monkeypatch):
    chamadas = []

    def fake_run(cmd, **kw):
        caminho = cmd[cmd.index("--secret-string") + 1].removeprefix("file://")
        chamadas.append((cmd, json.loads(open(caminho, encoding="utf-8").read()), caminho))

        class R:
            returncode = 0
            stderr = ""
        return R()

    monkeypatch.setattr("infra.gravar_segredo.subprocess.run", fake_run)
    gravar("staging", COMPLETO)
    cmd, conteudo, caminho = chamadas[0]
    assert cmd[:4] == ["aws", "secretsmanager", "put-secret-value", "--secret-id"]
    assert cmd[4] == "quantum-staging-app" and conteudo == COMPLETO
    assert all(v not in " ".join(cmd) for v in COMPLETO.values())     # valor nunca na linha de comando
    import os
    assert not os.path.exists(caminho)


def test_ambiente_invalido_falha():
    with pytest.raises(ErroSegredo):
        gravar("dev", COMPLETO)
