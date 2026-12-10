"""GitOps (ADR 008): gitops/<amb>/agents.yaml válido, hash dos prompts igual ao do Terraform e variáveis da task."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from infra import gitops

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo(tmp_path):
    """Cópia mínima do repositório: os dois agents.yaml e os arquivos de prompt."""
    for amb in gitops.AMBIENTES:
        destino = tmp_path / "gitops" / amb
        destino.mkdir(parents=True)
        shutil.copy(RAIZ / "gitops" / amb / "agents.yaml", destino / "agents.yaml")
    for a in gitops.carregar("staging").prompts.arquivos:
        (tmp_path / a).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(RAIZ / a, tmp_path / a)
    return tmp_path


def _editar(repo: Path, amb: str, mudar) -> None:
    caminho = repo / "gitops" / amb / "agents.yaml"
    dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
    mudar(dados)
    caminho.write_text(yaml.safe_dump(dados), encoding="utf-8")


def test_repositorio_atual_e_valido():
    assert gitops.validar() == []


def test_staging_e_prod_usam_o_modelo_calibrado_no_gate():
    s, p = gitops.carregar("staging"), gitops.carregar("prod")
    assert s.modelo.provedor == p.modelo.provedor == "anthropic"
    assert s.ambiente == "staging" and p.ambiente == "prod"


def test_mudar_um_prompt_sem_atualizar_staging_reprova(repo):
    arquivo = repo / gitops.carregar("staging", repo).prompts.arquivos[0]
    arquivo.write_text(arquivo.read_text(encoding="utf-8") + "\n# prompt novo\n", encoding="utf-8")
    problemas = gitops.validar(repo)
    assert len(problemas) == 1 and "atualize prompts.versao em gitops/staging" in problemas[0]
    novo = gitops.versao_dos_prompts(gitops.carregar("staging", repo).prompts.arquivos, repo)
    _editar(repo, "staging", lambda d: d["prompts"].update(versao=novo))
    assert gitops.validar(repo) == []          # prod pode ficar atrás: promover é o PR em gitops/prod


def test_hash_ignora_final_de_linha_como_o_terraform(repo):
    arquivos = gitops.carregar("staging", repo).prompts.arquivos
    antes = gitops.versao_dos_prompts(arquivos, repo)
    alvo = repo / arquivos[0]
    alvo.write_bytes(alvo.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert gitops.versao_dos_prompts(arquivos, repo) == antes


@pytest.mark.parametrize("mudar,trecho", [
    (lambda d: d.update(ambiente="prod"), "ambiente"),
    (lambda d: d["modelo"].update(provedor="openai"), "provedor"),
    (lambda d: d["decodificacao"].update(temperature=2), "temperature"),
    (lambda d: d["recuperacao"].update(k=0), "k"),
    (lambda d: d["flags"].update(multiagente_ativado=False), "multiagente_ativado"),
    (lambda d: d.update(chave_desconhecida=1), "chave_desconhecida"),
    (lambda d: d["prompts"].update(arquivos=["../fora.py"]), "fora do repositório"),
])
def test_configuracao_invalida_e_recusada_com_o_motivo(repo, mudar, trecho):
    _editar(repo, "staging", mudar)
    problemas = gitops.validar(repo)
    assert problemas and trecho in problemas[0]


def test_staging_e_prod_precisam_listar_os_mesmos_arquivos(repo):
    _editar(repo, "prod", lambda d: d["prompts"].update(arquivos=d["prompts"]["arquivos"][:1]))
    assert any("arquivos de prompt diferentes" in p for p in gitops.validar(repo))


def test_variaveis_da_task_e_do_gate():
    env = gitops.variaveis(gitops.carregar("staging"))
    assert env["LLM_PROVIDER"] == "anthropic" and env["ANTHROPIC_LLM_MODEL"] and env["VOYAGE_EMBEDDING_MODEL"]
    assert env["LLM_MAX_TOKENS"] == "4096" and env["RETRIEVAL_K"] == "5" and env["RECUPERACAO_MINIMA"] == "0.55"
    assert "LLM_TEMPERATURE" not in env        # nulo = padrão do provedor


def test_cli(capsys):
    assert gitops.main(["validar"]) == 0
    assert gitops.main(["env", "staging"]) == 0 and "ANTHROPIC_LLM_MODEL=" in capsys.readouterr().out
    assert gitops.main(["env", "dev"]) == 1
    assert gitops.main(["outro"]) == 2
