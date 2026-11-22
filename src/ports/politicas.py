from typing import Protocol

from src.domain.area import Area
from src.domain.politica import RegraPolitica


class PoliticaSourcePort(Protocol):
    def load(self) -> dict[Area, list[RegraPolitica]]:
        """Regras de cada uma das cinco areas; falha se faltar alguma area ou houver id repetido."""
        ...
