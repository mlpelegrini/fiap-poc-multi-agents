"""Trace em JSONL: um arquivo por chamado (`<dir>/<ticket_id>.jsonl`), um evento por linha.

Escreve e descarrega a cada evento, para que uma falha no meio do fluxo ainda deixe rastro.
"""
import re
from pathlib import Path

from pydantic import ValidationError

from src.domain.errors import TraceError
from src.ports.trace import TraceEvent


_RESERVADOS_WINDOWS = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.IGNORECASE)


def _nome_seguro(ticket_id: str) -> str:
    """O id vem do usuario: nunca pode escapar do diretorio de traces nem virar dispositivo do Windows."""
    nome = re.sub(r"[^A-Za-z0-9._-]", "_", ticket_id).lstrip(".") or "_"
    return f"_{nome}" if _RESERVADOS_WINDOWS.match(nome) else nome


class JsonlTrace:
    def __init__(self, diretorio: Path | str):
        self._dir = Path(diretorio)

    def _arquivo(self, ticket_id: str) -> Path:
        return self._dir / f"{_nome_seguro(ticket_id)}.jsonl"

    def record(self, event: TraceEvent) -> None:
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            with self._arquivo(event.ticket_id).open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(event.model_dump_json() + "\n")
                fh.flush()
        except OSError as e:
            raise TraceError(f"nao foi possivel gravar o trace de {event.ticket_id}: {e}") from e

    def read(self, ticket_id: str) -> list[TraceEvent]:
        arquivo = self._arquivo(ticket_id)
        if not arquivo.is_file():
            return []
        eventos = []
        with arquivo.open(encoding="utf-8") as fh:
            for n, linha in enumerate(fh, start=1):
                if not linha.strip():
                    continue
                try:
                    eventos.append(TraceEvent.model_validate_json(linha))
                except ValidationError as e:
                    raise TraceError(f"linha {n} de {arquivo.name} invalida: {e}") from e
        return eventos
