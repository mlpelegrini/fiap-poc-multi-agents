"""Parametros de decisao do dominio (regras de quando ha lacuna / baixa confianca)."""
from pydantic import BaseModel, ConfigDict, Field


class Limiares(BaseModel):
    model_config = ConfigDict(frozen=True)
    # Melhor cosseno da busca filtrada pela area abaixo disso => lacuna 'recuperacao_fraca'.
    # Calibrado (C1) em leave-one-out na base inteira, Voyage e OpenAI: 0,55 da falso alarme <= 1,3% na area
    # certa e detecta 80-100% dos textos fora de escopo. Recalibrar se mudar o embedding ou o conteudo indexado.
    recuperacao_minima: float = Field(default=0.55, gt=0.0, lt=1.0)
    # Confianca do classificador abaixo disso => tratar como baixa confianca.
    confianca_minima: float = Field(default=0.5, gt=0.0, lt=1.0)


LIMIARES = Limiares()
