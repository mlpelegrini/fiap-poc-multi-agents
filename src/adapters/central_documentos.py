"""Central de documentos (base de KM&PE): leitura, curadoria, divisao em trechos e busca por area e vigencia.

- Curadoria (data/curadoria-central.json): entram so os publicos listados (cliente e revogada) e todo documento
  curado precisa dizer a quais areas serve; documento novo sem area ou area desconhecida e erro de carga.
- Trechos: uma clausula (###) por trecho, com o titulo do documento e da secao como contexto (parent context);
  o texto de abertura de uma secao (antes da primeira clausula) vira trecho proprio, e as perguntas frequentes
  viram um trecho por pergunta. Tabelas ficam inteiras no trecho.
- Busca: hibrida (mesmo nucleo dos casos), restrita aos documentos da area vigentes na data de referencia.
"""
import json
import re
import unicodedata
from pathlib import Path

from src.adapters.hybrid_retriever import IndiceHibrido
from src.domain.area import Area
from src.domain.errors import KnowledgeBaseError
from src.domain.politica import DocumentoCentral, RegraPolitica, vigencia_do_manifesto
from src.ports.embedding import EmbeddingPort

_H2, _H3 = re.compile(r"^##\s+(.+?)\s*$"), re.compile(r"^###\s+(.+?)\s*$")
_PERGUNTA = re.compile(r"^\*\*.+\*\*\s*$")


def _slug(texto: str, limite: int = 48) -> str:
    s = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limite].rstrip("-") or "secao"


def dividir_em_trechos(doc_id: str, markdown: str) -> list[RegraPolitica]:
    trechos: list[RegraPolitica] = []
    usados: set[str] = set()
    h2 = h3 = None
    faq, n_pergunta = False, 0
    rotulo, corpo = "inicio", []

    def fechar() -> None:
        texto = "\n".join(corpo).strip()
        if not texto:
            return
        base = _slug(rotulo)
        sid, n = base, 2
        while sid in usados:
            sid, n = f"{base}-{n}", n + 1
        usados.add(sid)
        titulo = " > ".join(t for t in (h2, h3) if t) or "Texto do documento"
        trechos.append(RegraPolitica(id=f"{doc_id}#{sid}", documento=doc_id, titulo=titulo, texto=texto))

    for linha in markdown.splitlines():
        if linha.startswith("# ") or linha.strip() == "---":
            continue
        if m := _H2.match(linha):
            fechar()
            h2, h3, corpo = m.group(1), None, []
            rotulo, faq = h2, "perguntas frequentes" in h2.lower()
        elif m := _H3.match(linha):
            fechar()
            h3, corpo = m.group(1), []
            # clausula numerada ('3.1 ...') ja e unica no documento; sem numero, prefixa a secao para desambiguar
            rotulo = h3 if re.match(r"^\d", h3) else f"{h2 or ''} {h3}"
        elif faq and _PERGUNTA.match(linha.strip()):
            fechar()
            n_pergunta += 1
            corpo, rotulo = [linha.strip()], f"{h2} {n_pergunta}"
        else:
            corpo.append(linha)
    fechar()
    return trechos


def carregar_central(diretorio: Path | str, curadoria: Path | str) -> tuple[list[DocumentoCentral], list[RegraPolitica]]:
    """Documentos curados (com areas e vigencia) e seus trechos. Falha alto em qualquer inconsistencia."""
    d = Path(diretorio)
    manifesto_path, curadoria_path = d / "manifest.json", Path(curadoria)
    for p in (manifesto_path, curadoria_path):
        if not p.is_file():
            raise KnowledgeBaseError(f"arquivo da central de documentos nao encontrado: {p}")
    manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
    cur = json.loads(curadoria_path.read_text(encoding="utf-8"))
    publicos, mapa = set(cur.get("publicos") or []), cur.get("areas") or {}
    curados = {i: m for i, m in manifesto.items() if m.get("publico") in publicos}
    if sem_area := sorted(set(curados) - set(mapa)):
        raise KnowledgeBaseError(f"documento(s) curado(s) sem area definida na curadoria: {', '.join(sem_area)}")
    if sobrando := sorted(set(mapa) - set(curados)):
        raise KnowledgeBaseError(f"curadoria cita documento(s) fora da curadoria/manifesto: {', '.join(sobrando)}")

    documentos, trechos = [], []
    for doc_id, meta in curados.items():
        areas = _areas(doc_id, mapa[doc_id])
        inicio, fim = vigencia_do_manifesto(meta.get("vigencia", ""))
        arquivo = d / f"{doc_id}.md"
        if not arquivo.is_file():
            raise KnowledgeBaseError(f"documento do manifesto sem arquivo: {arquivo}")
        documentos.append(DocumentoCentral(id=doc_id, titulo=meta.get("titulo", doc_id), publico=meta["publico"],
                                           vigencia_inicio=inicio, vigencia_fim=fim, areas=areas))
        doc_trechos = dividir_em_trechos(doc_id, arquivo.read_text(encoding="utf-8"))
        if not doc_trechos:
            raise KnowledgeBaseError(f"documento sem texto aproveitavel: {arquivo}")
        trechos += doc_trechos
    return documentos, trechos


def _areas(doc_id: str, valores: list[str]) -> frozenset[Area]:
    if "*" in valores:
        return frozenset(Area)
    try:
        return frozenset(Area(v) for v in valores)
    except ValueError as e:
        raise KnowledgeBaseError(f"area invalida na curadoria de {doc_id}: {e}") from e


class PoliticaCentral:
    """PoliticaPort sobre a central curada."""

    def __init__(self, documentos: list[DocumentoCentral], trechos: list[RegraPolitica], embedding: EmbeddingPort):
        self._docs = {d.id: d for d in documentos}
        self._trechos = list(trechos)
        self._por_id = {t.id: t for t in trechos}
        self._indice = IndiceHibrido(embedding, "politicas")
        self._indice.indexar([t.id for t in trechos], [self._indexado(t) for t in trechos])

    def _indexado(self, t: RegraPolitica) -> str:
        return f"{self._docs[t.documento].titulo}. {t.titulo}.\n{t.texto}"

    def vigentes(self, area: Area, data_referencia: str) -> list[RegraPolitica]:
        return [t for t in self._trechos
                if area in self._docs[t.documento].areas and self._docs[t.documento].vigente_em(data_referencia)]

    def buscar(self, consulta: str, area: Area, data_referencia: str, k: int) -> list[RegraPolitica]:
        permitidos = [t.id for t in self.vigentes(area, data_referencia)]
        return [self._por_id[i] for i, _ in self._indice.ranquear(consulta, permitidos, k)]

    def buscar_em_tudo(self, consulta: str, data_referencia: str, k: int) -> list[RegraPolitica]:
        """Sem filtro de area (usado so na medicao com as perguntas de referencia de KM&PE)."""
        permitidos = [t.id for t in self._trechos if self._docs[t.documento].vigente_em(data_referencia)]
        return [self._por_id[i] for i, _ in self._indice.ranquear(consulta, permitidos, k)]

    def titulo_do_documento(self, doc_id: str) -> str:
        return self._docs[doc_id].titulo
