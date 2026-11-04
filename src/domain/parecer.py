from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.area import Area
from src.domain.models import Evidence, Gap
from src.domain.status import TicketStatus


class Parecer(BaseModel):
    """Mensagem estruturada entre subagente e orquestrador (nao e a resposta ao usuario)."""
    model_config = ConfigDict(frozen=True)
    area: Area
    conclusao: str
    status_sugerido: TicketStatus
    evidencias: list[Evidence] = Field(default_factory=list)
    gaps: list[Gap] = Field(default_factory=list)
    acoes_cliente: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _valida(self):
        if not self.status_sugerido.is_final:
            raise ValueError("parecer precisa de status final")
        if self.status_sugerido is TicketStatus.RESOLVIDO and not self.evidencias:
            raise ValueError("RESOLVIDO exige ao menos uma evidencia citada")
        return self
