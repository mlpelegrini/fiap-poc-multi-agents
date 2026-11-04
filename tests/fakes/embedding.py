"""Embedding deterministico (hash de tokens) so para testes; NUNCA usado em producao."""
import hashlib
import math
import re
import unicodedata

DIM = 256


def tokens(texto: str) -> list[str]:
    s = unicodedata.normalize("NFKD", texto.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", s)


class HashEmbedding:
    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            v = [0.0] * DIM
            for tok in tokens(t):
                v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % DIM] += 1.0
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / n for x in v])
        return out
