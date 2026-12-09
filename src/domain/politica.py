"""Politicas oficiais da central de documentos (base de KM&PE): documentos, vigencia e trechos citaveis.

Regras puras: a curadoria (publico do documento) e a vigencia na data de referencia do chamado decidem o que
um subagente pode usar. Versoes revogadas continuam validas para chamados abertos durante a vigencia delas.
"""
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain.area import Area


class DocumentoCentral(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str = Field(min_length=1)
    titulo: str
    publico: str
    vigencia_inicio: str | None = None      # AAAA-MM-DD; None = sem vigencia definida
    vigencia_fim: str | None = None         # None = em vigor (sem data de fim)
    areas: frozenset[Area] = frozenset()

    def vigente_em(self, data: str) -> bool:
        """Sem vigencia definida o documento nao tem valor normativo datado: nunca e 'vigente'."""
        if self.vigencia_inicio is None:
            return False
        return self.vigencia_inicio <= data and (self.vigencia_fim is None or data <= self.vigencia_fim)


def vigencia_do_manifesto(valor: str) -> tuple[str | None, str | None]:
    """'inicio/fim' do manifesto -> (inicio, fim); fim vazio = em vigor; valor vazio = sem vigencia."""
    if not (valor or "").strip():
        return None, None
    inicio, _, fim = valor.partition("/")
    return inicio.strip() or None, fim.strip() or None


class RegraPolitica(BaseModel):
    """Trecho citavel de um documento oficial (uma clausula ou secao). `id` = '<documento>#<secao>'."""
    model_config = ConfigDict(frozen=True)
    id: str = Field(min_length=1)
    documento: str = Field(min_length=1)
    titulo: str
    texto: str = Field(min_length=1)

    @property
    def fonte(self) -> str:
        secao = self.id.split("#", 1)[1] if "#" in self.id else ""
        return f"central-documentos/{self.documento}.md" + (f"#{secao}" if secao else "")


class RegraAplicada(BaseModel):
    """Trecho citado pelo subagente junto de COMO ele se aplica ao caso (torna a citacao auditavel)."""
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
