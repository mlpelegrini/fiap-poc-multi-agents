"""Busca hibrida: BM25 (lexical) + embeddings no Chroma (denso), fundidos por RRF.

Ordem de relevancia = RRF das duas listas. O `score` reportado e o cosseno do embedding
(0..1): absoluto e comparavel entre consultas, usado pelo dominio para detectar
recuperacao fraca (RRF nao serve de limiar: depende so de posicoes).
As bases sao pequenas (200 chamados, algumas centenas de trechos de politica), entao o ramo denso
ranqueia todos os candidatos permitidos.
"""
import uuid

import chromadb
from rank_bm25 import BM25Okapi

from src.adapters.text import tokenize
from src.domain.errors import RetrievalError
from src.domain.models import Chamado, Evidence
from src.ports.embedding import EmbeddingPort

_RRF_K = 60


class IndiceHibrido:
    """Indice generico (id -> texto). Quem usa decide o filtro (`permitidos`) e o que cada id significa."""

    def __init__(self, embedding: EmbeddingPort, nome: str = "indice"):
        self._emb = embedding
        self._client = chromadb.EphemeralClient(settings=chromadb.Settings(anonymized_telemetry=False))
        self._name = f"{nome}_{uuid.uuid4().hex}"  # isolamento entre instancias
        self._col = None
        self._ids: list[str] = []
        self._bm25: BM25Okapi | None = None

    def indexar(self, ids: list[str], textos: list[str]) -> None:
        if not ids:
            raise RetrievalError("nada para indexar")
        if len(set(ids)) != len(ids):
            raise RetrievalError("ids repetidos no indice")
        if self._col is not None:
            self._client.delete_collection(self._name)
        self._col = self._client.create_collection(self._name, configuration={"hnsw": {"space": "cosine"}})
        self._ids = list(ids)
        self._col.add(ids=self._ids, documents=list(textos), embeddings=self._emb.embed(list(textos)),
                      metadatas=[{"cid": i} for i in self._ids])
        self._bm25 = BM25Okapi([tokenize(t) for t in textos])

    def ranquear(self, consulta: str, permitidos: list[str], k: int) -> list[tuple[str, float]]:
        """Top-k (id, cosseno) entre os `permitidos`, na ordem do RRF."""
        if self._col is None or self._bm25 is None:
            raise RetrievalError("indice vazio: indexe antes de buscar")
        if not permitidos:
            return []
        ok = set(permitidos)
        filtro = {} if len(ok) == len(self._ids) else {"where": {"cid": {"$in": sorted(ok)}}}
        r = self._col.query(query_embeddings=self._emb.embed([consulta]), n_results=len(ok), **filtro)
        cos = {i: max(0.0, min(1.0, 1.0 - d)) for i, d in zip(r["ids"][0], r["distances"][0])}
        rank_denso = sorted(cos, key=cos.get, reverse=True)

        bm = self._bm25.get_scores(tokenize(consulta))
        lex = {i: s for i, s in zip(self._ids, bm) if i in ok and s > 0}
        rank_lex = sorted(lex, key=lex.get, reverse=True)

        rrf: dict[str, float] = {}
        for ranking in (rank_denso, rank_lex):
            for pos, i in enumerate(ranking):
                rrf[i] = rrf.get(i, 0.0) + 1.0 / (_RRF_K + pos + 1)
        top = sorted(rrf, key=lambda i: (rrf[i], cos.get(i, 0.0)), reverse=True)[:k]
        return [(i, cos.get(i, 0.0)) for i in top]


class ChromaHybridRetriever:
    """Casos anteriores (chamados da base) com filtro por classe e exclusao do proprio chamado."""

    def __init__(self, embedding: EmbeddingPort):
        self._indice = IndiceHibrido(embedding, "chamados")
        self._por_id: dict[str, Chamado] = {}
        self._ordem: list[Chamado] = []

    def index(self, chamados: list[Chamado]) -> None:
        if not chamados:
            raise RetrievalError("nada para indexar")
        self._indice.indexar([c.id for c in chamados], [c.conteudo_indexado() for c in chamados])
        self._ordem = list(chamados)
        self._por_id = {c.id: c for c in chamados}

    def search(self, query: str, k: int = 5, classes: frozenset[str] | None = None,
               excluir_ids: frozenset[str] = frozenset()) -> list[Evidence]:
        if not self._ordem:
            raise RetrievalError("indice vazio: chame index() antes de search()")
        permitidos = [c.id for c in self._ordem
                      if c.id not in excluir_ids and (classes is None or c.classe in classes)]
        return [self._por_id[i].como_evidencia(cos) for i, cos in self._indice.ranquear(query, permitidos, k)]
