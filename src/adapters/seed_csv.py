"""Leitura SOMENTE LEITURA do CSV para a seed (colunas de cliente, preco e data que a base do RAG nao usa)."""
import csv
from decimal import Decimal
from pathlib import Path

from src.application.seed import LinhaSeed
from src.domain.errors import KnowledgeBaseError


def ler_linhas_seed(caminho: Path | str) -> list[LinhaSeed]:
    caminho = Path(caminho)
    if not caminho.is_file():
        raise KnowledgeBaseError(f"arquivo da base nao encontrado: {caminho}")
    with caminho.open(encoding="utf-8-sig", newline="") as fh:
        linhas = []
        for n, r in enumerate(csv.DictReader(fh, delimiter=";"), start=2):
            try:
                linhas.append(LinhaSeed(
                    chamado_id=r["id_reclamacao"].strip(), cliente_id=r["id_cliente"].strip(),
                    tipo_cliente=r["tipo_cliente"].strip(), produto=r["nome_produto"].strip(),
                    categoria=r["categoria_produto"].strip(), vendedor=r["vendedor"].strip(),
                    tipo_vendedor=r["tipo_vendedor"].strip(), data_compra=r["data_compra"].strip(),
                    valor_centavos=int((Decimal(r["preco"].strip().replace(",", ".")) * 100).to_integral_value()),
                    classe=r["classe"].strip()))
            except (KeyError, ValueError, ArithmeticError) as e:
                raise KnowledgeBaseError(f"linha {n} do CSV invalida para a seed: {e!r}") from e
    return linhas
