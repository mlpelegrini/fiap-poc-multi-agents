from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.area import Area
from src.domain.policy import LIMIARES


class AreaChoice(BaseModel):
    model_config = ConfigDict(frozen=True)
    area: Area
    confianca: float = Field(ge=0.0, le=1.0)
    justificativa: str
    precisa_escalar: bool = False


class RoutingDecision(BaseModel):
    """Decisao do classificador (traduzida do tool_use do modelo).

    `escolhas` vazio = o modelo nao chamou nenhuma tool; exige `mensagem_modelo`
    (pergunta/explicacao do proprio modelo). Nunca ha rota padrao.
    """
    model_config = ConfigDict(frozen=True)
    escolhas: list[AreaChoice]
    mensagem_modelo: str | None = None

    @model_validator(mode="after")
    def _valida(self):
        areas = [e.area for e in self.escolhas]
        if len(areas) != len(set(areas)):
            raise ValueError("area duplicada no roteamento")
        if not areas and not (self.mensagem_modelo or "").strip():
            raise ValueError("sem rota exige mensagem explicita do modelo")
        return self

    @property
    def areas(self) -> list[Area]:
        return [e.area for e in self.escolhas]

    @property
    def multiarea(self) -> bool:
        return len(self.escolhas) > 1

    @property
    def sem_rota(self) -> bool:
        return not self.escolhas

    @property
    def precisa_escalar(self) -> bool:
        return any(e.precisa_escalar for e in self.escolhas)

    def baixa_confianca(self, limiar: float = LIMIARES.confianca_minima) -> bool:
        return any(e.confianca < limiar for e in self.escolhas)
