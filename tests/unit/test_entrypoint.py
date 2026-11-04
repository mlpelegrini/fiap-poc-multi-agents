"""`python -m src` de verdade (subprocesso), sem chaves e sem .env: nada de rede, nada de traceback."""
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CHAVES = ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "VOYAGE_API_KEY", "LLM_MODEL", "LLM_PROVIDER", "EMBEDDING_MODEL",
          "OPENAI_LLM_MODEL", "OPENAI_EMBEDDING_MODEL", "ANTHROPIC_LLM_MODEL", "VOYAGE_EMBEDDING_MODEL")


def rodar(*args, tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in CHAVES}
    env["ENV_FILE"] = str(tmp_path / "nao-existe.env")   # nunca ler o .env real do desenvolvedor
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([sys.executable, "-m", "src", *args], cwd=RAIZ, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=120)


def test_ajuda_lista_os_comandos_sem_exigir_configuracao(tmp_path):
    r = rodar("--help", tmp_path=tmp_path)
    assert r.returncode == 0 and "atender" in r.stdout and "trace" in r.stdout


def test_sem_chaves_atender_falha_cedo_listando_o_que_falta(tmp_path):
    r = rodar("atender", "meu pedido nao chegou", tmp_path=tmp_path)
    assert r.returncode == 1
    saida = r.stdout + r.stderr
    assert "LLM_MODEL" in saida and "EMBEDDING_MODEL" in saida and "OPENAI_API_KEY" in saida and ".env.example" in saida
    assert "Traceback" not in saida


def test_uso_incorreto_nao_exige_configuracao(tmp_path):
    r = rodar("atender", tmp_path=tmp_path)
    assert r.returncode == 2 and "Traceback" not in r.stdout + r.stderr


def test_duas_chaves_sem_terminal_e_sem_llm_provider_falham_pedindo_a_escolha(tmp_path):
    env_file = tmp_path / "dois.env"
    env_file.write_text("OPENAI_API_KEY=a\nANTHROPIC_API_KEY=b\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in CHAVES}
    env.update(ENV_FILE=str(env_file), PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-m", "src", "atender", "oi"], cwd=RAIZ, env=env, capture_output=True,
                       text=True, encoding="utf-8", timeout=120, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "LLM_PROVIDER" in r.stdout + r.stderr and "Traceback" not in r.stdout + r.stderr
