from typing import Protocol

from src.domain.models import Chamado, Evidence


class RetrieverPort(Protocol):
    def index(self, chamados: list[Chamado]) -> None: ...

    def search(self, query: str, k: int = 5, classes: frozenset[str] | None = None,
               excluir_ids: frozenset[str] = frozenset()) -> list[Evidence]:
        """Evidencias em ordem de relevancia; `score` em [0,1] e comparavel entre consultas."""
        ...
