"""Retriever hibrido: BM25 (lexical) + embeddings no Chroma (denso), fundidos por RRF.

Ordem de relevancia = RRF das duas listas. O `score` reportado e o cosseno do embedding
(0..1): absoluto e comparavel entre consultas, usado pelo dominio para detectar
recuperacao fraca (RRF nao serve de limiar: depende so de posicoes).
A base e pequena (200 chamados), entao o ramo denso ranqueia todos os candidatos filtrados.
"""
import uuid

import chromadb
from rank_bm25 import BM25Okapi

from src.adapters.text import tokenize
from src.domain.errors import RetrievalError
from src.domain.models import Chamado, Evidence
from src.ports.embedding import EmbeddingPort

_RRF_K = 60


class ChromaHybridRetriever:
    def __init__(self, embedding: EmbeddingPort):
        self._emb = embedding
        self._client = chromadb.EphemeralClient(
            settings=chromadb.Settings(anonymized_telemetry=False))
        self._name = f"chamados_{uuid.uuid4().hex}"  # isolamento entre instancias
        self._col = None
        self._por_id: dict[str, Chamado] = {}
        self._ordem: list[Chamado] = []
        self._bm25: BM25Okapi | None = None

    def index(self, chamados: list[Chamado]) -> None:
        if not chamados:
            raise RetrievalError("nada para indexar")
        if self._col is not None:
            self._client.delete_collection(self._name)
        self._col = self._client.create_collection(self._name, configuration={"hnsw": {"space": "cosine"}})
        self._ordem = list(chamados)
        self._por_id = {c.id: c for c in chamados}
        docs = [c.conteudo_indexado() for c in chamados]
        self._col.add(ids=[c.id for c in chamados], documents=docs,
                      embeddings=self._emb.embed(docs),
                      metadatas=[{"classe": c.classe, "cid": c.id} for c in chamados])
        self._bm25 = BM25Okapi([tokenize(d) for d in docs])

    def search(self, query: str, k: int = 5, classes: frozenset[str] | None = None,
               excluir_ids: frozenset[str] = frozenset()) -> list[Evidence]:
        if self._col is None or self._bm25 is None:
            raise RetrievalError("indice vazio: chame index() antes de search()")
        permitidos = [c for c in self._ordem
                      if c.id not in excluir_ids and (classes is None or c.classe in classes)]
        if not permitidos:
            return []
        ids_ok = {c.id for c in permitidos}

        where = []
        if classes is not None:
            where.append({"classe": {"$in": sorted(classes)}})
        if excluir_ids:
            where.append({"cid": {"$nin": sorted(excluir_ids)}})
        kwargs = {}
        if where:
            kwargs["where"] = where[0] if len(where) == 1 else {"$and": where}
        r = self._col.query(query_embeddings=self._emb.embed([query]),
                            n_results=len(permitidos), **kwargs)
        cos = {i: max(0.0, min(1.0, 1.0 - d)) for i, d in zip(r["ids"][0], r["distances"][0])}
        rank_denso = sorted(cos, key=cos.get, reverse=True)

        bm = self._bm25.get_scores(tokenize(query))
        lex = {c.id: s for c, s in zip(self._ordem, bm) if c.id in ids_ok and s > 0}
        rank_lex = sorted(lex, key=lex.get, reverse=True)

        rrf: dict[str, float] = {}
        for ranking in (rank_denso, rank_lex):
            for pos, cid in enumerate(ranking):
                rrf[cid] = rrf.get(cid, 0.0) + 1.0 / (_RRF_K + pos + 1)
        top = sorted(rrf, key=lambda i: (rrf[i], cos.get(i, 0.0)), reverse=True)[:k]
        return [self._por_id[i].como_evidencia(cos.get(i, 0.0)) for i in top]
