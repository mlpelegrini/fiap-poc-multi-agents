import csv
from pathlib import Path

from src.domain.errors import KnowledgeBaseError
from src.domain.models import Chamado

_OBRIGATORIAS = ["id_reclamacao", "nome_produto", "categoria_produto", "vendedor", "tipo_vendedor",
                 "tipo_cliente", "texto_reclamacao", "categoria_informada_cliente", "classe"]


class CsvKnowledgeSource:
    """Le o CSV original (somente leitura, `;`, UTF-8). Nunca altera o arquivo."""

    def __init__(self, path: Path | str):
        self._path = Path(path)

    def load(self) -> list[Chamado]:
        if not self._path.is_file():
            raise KnowledgeBaseError(f"arquivo da base nao encontrado: {self._path}")
        with self._path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=";")
            faltando = [c for c in _OBRIGATORIAS if c not in (reader.fieldnames or [])]
            if faltando:
                raise KnowledgeBaseError(f"colunas ausentes no CSV: {', '.join(faltando)}")
            chamados = []
            for linha, row in enumerate(reader, start=2):
                vazios = [c for c in _OBRIGATORIAS if not (row.get(c) or "").strip()]
                if vazios:
                    raise KnowledgeBaseError(
                        f"linha {linha} ({row.get('id_reclamacao') or '?'}): campos vazios: {', '.join(vazios)}")
                chamados.append(Chamado(
                    id=row["id_reclamacao"].strip(), linha_csv=linha, texto=row["texto_reclamacao"].strip(),
                    produto=row["nome_produto"].strip(), categoria_produto=row["categoria_produto"].strip(),
                    vendedor=row["vendedor"].strip(), tipo_vendedor=row["tipo_vendedor"].strip(),
                    tipo_cliente=row["tipo_cliente"].strip(), classe=row["classe"].strip(),
                    categoria_informada=row["categoria_informada_cliente"].strip(),
                    preco=(row.get("preco") or "").strip() or None,
                    data_compra=(row.get("data_compra") or "").strip() or None,
                    data_abertura=(row.get("data_abertura") or "").strip() or None))
        return chamados
