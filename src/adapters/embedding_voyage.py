import httpx

from src.domain.errors import ConfigurationError, RetrievalError

_URL = "https://api.voyageai.com/v1/embeddings"


class VoyageEmbedding:
    """Adaptador real de EmbeddingPort via Voyage AI (a Anthropic nao oferece API de embeddings e recomenda
    a Voyage). Mesmo vetor para documento e consulta: a porta nao distingue os dois usos."""

    def __init__(self, model: str, api_key: str | None, client: httpx.Client | None = None,
                 tamanho_lote: int = 128):
        if not api_key:
            raise ConfigurationError("VOYAGE_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
        if not model:
            raise ConfigurationError("modelo de embeddings da Voyage nao definido (VOYAGE_EMBEDDING_MODEL).")
        self._model, self._key, self._lote = model, api_key, tamanho_lote
        self._client = client or httpx.Client(timeout=60.0)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._lote):
            out += self._lote_de(texts[i:i + self._lote])
        return out

    def _lote_de(self, lote: list[str]) -> list[list[float]]:
        try:
            r = self._client.post(_URL, headers={"Authorization": f"Bearer {self._key}"},
                                  json={"model": self._model, "input": lote})
            r.raise_for_status()
            data = r.json()["data"]
        except httpx.HTTPStatusError as e:
            raise RetrievalError(f"falha na chamada a Voyage: HTTP {e.response.status_code} - "
                                 f"{e.response.text[:200]}") from None
        except (httpx.HTTPError, KeyError, ValueError) as e:
            raise RetrievalError(f"falha na chamada a Voyage: {type(e).__name__}") from None
        if len(data) != len(lote):
            raise RetrievalError(f"a Voyage devolveu {len(data)} vetores para {len(lote)} textos")
        return [d["embedding"] for d in sorted(data, key=lambda d: d["index"])]
