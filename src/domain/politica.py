"""Regra da politica de uma area: criterio de decisao escrito pelo grupo (data/politicas/<area>.md)."""
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain.area import Area


class RegraPolitica(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str = Field(min_length=1)
    area: Area
    titulo: str
    texto: str = Field(min_length=1)

    @property
    def fonte(self) -> str:
        return f"politicas/{self.area.value}.md#{self.id}"


class RegraAplicada(BaseModel):
    """Regra citada pelo subagente junto de COMO ela se aplica ao caso (torna a citacao auditavel)."""
    model_config = ConfigDict(frozen=True)
    regra: RegraPolitica
    como_se_aplica: str

    @field_validator("como_se_aplica")
    @classmethod
    def _nao_vazio(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("como_se_aplica vazio: a citacao precisa dizer como a regra se aplica ao caso")
        return v.strip()

    @property
    def fonte(self) -> str:
        return self.regra.fonte
