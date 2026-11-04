from src.domain.errors import RetrievalError
from src.domain.models import Chamado, Evidence
from tests.fakes.embedding import tokens


class InMemoryRetriever:
    """Similaridade de Jaccard sobre tokens; so para testes."""

    def __init__(self):
        self._chamados: list[Chamado] = []

    def index(self, chamados: list[Chamado]) -> None:
        self._chamados = list(chamados)

    def search(self, query, k=5, classes=None, excluir_ids=frozenset()) -> list[Evidence]:
        if not self._chamados:
            raise RetrievalError("indice vazio: chame index() antes de search()")
        q = set(tokens(query))
        res = []
        for c in self._chamados:
            if c.id in excluir_ids or (classes is not None and c.classe not in classes):
                continue
            d = set(tokens(c.conteudo_indexado()))
            res.append(c.como_evidencia(len(q & d) / len(q | d) if q | d else 0.0))
        return sorted(res, key=lambda e: e.score, reverse=True)[:k]
