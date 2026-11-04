from src.domain.models import Chamado


class InMemoryKnowledgeSource:
    def __init__(self, chamados: list[Chamado]):
        self._chamados = list(chamados)

    def load(self) -> list[Chamado]:
        return list(self._chamados)
