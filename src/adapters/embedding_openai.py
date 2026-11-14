import os

from openai import OpenAI

from src.domain.errors import ConfigurationError, RetrievalError

# Maximo de textos por chamada. A OpenAI aceita lotes maiores, mas o endpoint compativel do Gemini
# (OPENAI_BASE_URL apontando para generativelanguage.googleapis.com) recusa mais de 100 por chamada.
_TAMANHO_LOTE = 100


class OpenAIEmbedding:
    """Adaptador real de EmbeddingPort. Falha cedo e claramente se faltar a chave.

    Serve a OpenAI e os endpoints compativeis com ela (ex.: Gemini via OPENAI_BASE_URL)."""

    def __init__(self, model: str, api_key: str | None = None, tamanho_lote: int = _TAMANHO_LOTE):
        key = api_key or os.getenv("OPENAI_API_KEY")
        if not key:
            raise ConfigurationError(
                "OPENAI_API_KEY ausente. Defina-a no ambiente ou em .env (veja .env.example).")
        if not model:
            raise ConfigurationError("modelo de embeddings da OpenAI nao definido (OPENAI_EMBEDDING_MODEL).")
        if tamanho_lote < 1:
            raise ConfigurationError("tamanho do lote de embeddings deve ser >= 1.")
        self._model, self._lote = model, tamanho_lote
        self._client = OpenAI(api_key=key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self._lote):
            out += self._lote_de(texts[i:i + self._lote])
        return out

    def _lote_de(self, lote: list[str]) -> list[list[float]]:
        dados = list(self._client.embeddings.create(model=self._model, input=lote).data)
        if len(dados) != len(lote):      # sem isso, um vetor a menos desalinharia a base inteira em silencio
            raise RetrievalError(f"a API devolveu {len(dados)} vetores para {len(lote)} textos")
        return [d.embedding for d in _na_ordem_de_envio(dados)]


def _na_ordem_de_envio(dados: list) -> list:
    """Devolve os vetores na ordem dos textos enviados, usando o `index` de cada um.

    - OpenAI: todos numerados (0..n-1) -> ordena pelo numero.
    - Gemini (endpoint compativel): omite o `index` quando ele vale 0, entao UM vetor chega sem numero.
      O numero que falta e deduzido: e o unico de 0..n-1 que ninguem usou.
    - Nenhum numerado: a ordem recebida e a de envio.
    Qualquer outra combinacao (repetidos, fora da faixa, mais de um sem numero) e ambigua e vira erro."""
    n = len(dados)
    indices = [d.index for d in dados]
    if all(i is None for i in indices):
        return dados
    presentes = [i for i in indices if i is not None]
    faltando = set(range(n)) - set(presentes)
    if len(set(presentes)) != len(presentes) or not set(presentes) <= set(range(n)) or len(faltando) > 1:
        raise RetrievalError(f"a API devolveu numeracao (`index`) inconsistente dos vetores: {indices[:10]}")
    completo = [next(iter(faltando)) if i is None else i for i in indices]
    return [d for _, d in sorted(zip(completo, dados), key=lambda par: par[0])]
