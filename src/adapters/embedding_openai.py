import os

from openai import OpenAI

from src.domain.errors import ConfigurationError


class OpenAIEmbedding:
    """Adaptador real de EmbeddingPort. Falha cedo e claramente se faltar a chave."""

    def __init__(self, model: str, api_key: str | None = None):
        key = api_key or os.getenv("OPENAI_API_KEY")
        if not key:
            raise ConfigurationError(
                "OPENAI_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
        if not model:
            raise ConfigurationError("modelo de embeddings da OpenAI nao definido (OPENAI_EMBEDDING_MODEL).")
        self._model = model
        self._client = OpenAI(api_key=key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        resp = self._client.embeddings.create(model=self._model, input=texts)
        return [d.embedding for d in sorted(resp.data, key=lambda d: d.index)]
