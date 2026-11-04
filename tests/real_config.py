"""Configuracao dos testes com provedores REAIS: vem so do ambiente do processo (nunca do .env). Sem o que
precisam, os testes sao pulados com aviso que diz o que falta."""
import os

import pytest

from src.bootstrap import Config
from src.domain.errors import ConfigurationError


def config_real(provedor: str | None = None) -> Config:
    env = dict(os.environ)
    if provedor:
        env["LLM_PROVIDER"] = provedor
    try:
        return Config.from_env(env)
    except ConfigurationError as e:
        faltas = "; ".join(l.strip(" -") for l in str(e).splitlines()[1:-1])
        pytest.skip(f"AVISO: configuracao real ausente ({provedor or 'provedor do ambiente'}): {faltas}")
