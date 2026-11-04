from typing import Protocol


class EmbeddingPort(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...
