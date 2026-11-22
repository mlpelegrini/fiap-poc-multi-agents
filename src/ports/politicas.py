from typing import Protocol

from src.domain.area import Area
from src.domain.politica import RegraPolitica


class PoliticaPort(Protocol):
    """Politicas oficiais ja curadas (so documentos do cliente)."""

    def buscar(self, consulta: str, area: Area, data_referencia: str, k: int) -> list[RegraPolitica]:
        """Trechos mais relevantes para a consulta, so de documentos da area vigentes na data (AAAA-MM-DD)."""
        ...

    def vigentes(self, area: Area, data_referencia: str) -> list[RegraPolitica]:
        """Todos os trechos da area vigentes na data (base para checar prazos e valores citados)."""
        ...
