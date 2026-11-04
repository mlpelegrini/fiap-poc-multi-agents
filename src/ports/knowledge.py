from typing import Protocol

from src.domain.models import Chamado


class KnowledgeSourcePort(Protocol):
    def load(self) -> list[Chamado]: ...
