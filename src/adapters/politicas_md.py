"""Le data/politicas/<area>.md: cada secao '## <ID> <titulo>' e uma regra (texto ate a proxima secao)."""
import re
from pathlib import Path

from src.domain.area import Area
from src.domain.errors import KnowledgeBaseError
from src.domain.politica import RegraPolitica

_SECAO = re.compile(r"^##\s+(\S+)\s+(.+?)\s*$")


class MarkdownPoliticas:
    def __init__(self, diretorio: Path | str):
        self._dir = Path(diretorio)

    def load(self) -> dict[Area, list[RegraPolitica]]:
        politicas: dict[Area, list[RegraPolitica]] = {}
        vistos: set[str] = set()
        for area in Area:
            arquivo = self._dir / f"{area.value}.md"
            if not arquivo.is_file():
                raise KnowledgeBaseError(f"politica da area {area.value} nao encontrada: {arquivo}")
            regras = _ler(arquivo.read_text(encoding="utf-8"), area)
            if not regras:
                raise KnowledgeBaseError(f"politica da area {area.value} sem nenhuma regra (secoes '## <ID> ...')")
            for r in regras:
                if r.id in vistos:
                    raise KnowledgeBaseError(f"id de regra repetido: {r.id}")
                vistos.add(r.id)
            politicas[area] = regras
        return politicas


def _ler(conteudo: str, area: Area) -> list[RegraPolitica]:
    regras: list[RegraPolitica] = []
    atual: tuple[str, str] | None = None
    linhas: list[str] = []

    def fechar() -> None:
        if atual is not None:
            regras.append(RegraPolitica(id=atual[0], area=area, titulo=atual[1], texto=" ".join(linhas).strip()))

    for linha in conteudo.splitlines():
        m = _SECAO.match(linha)
        if m:
            fechar()
            atual, linhas = (m.group(1), m.group(2)), []
        elif atual is not None and linha.strip() and not linha.startswith("#"):
            linhas.append(linha.strip())
    fechar()
    return regras
