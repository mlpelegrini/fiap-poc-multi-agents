"""Parametros de decisao do dominio (regras de quando ha lacuna / baixa confianca)."""
from pydantic import BaseModel, ConfigDict, Field


class Limiares(BaseModel):
    model_config = ConfigDict(frozen=True)
    # Melhor score de recuperacao (0..1) abaixo disso => lacuna 'recuperacao_fraca'.
    # Valor inicial: sera calibrado no M2 contra o retriever real.
    recuperacao_minima: float = Field(default=0.35, gt=0.0, lt=1.0)
    # Confianca do classificador abaixo disso => tratar como baixa confianca.
    confianca_minima: float = Field(default=0.5, gt=0.0, lt=1.0)


LIMIARES = Limiares()
