"""Interface web local (adaptador de entrada, como a CLI): so usa TicketHandlerPort e TracePort.

Seguranca: servidor feito para `localhost`, sem autenticacao. Por isso recusa Host e Origin que nao sejam
locais (contra DNS rebinding e contra POST vindo de outro site aberto no mesmo navegador, que gastaria a
chave de API) e a pagina nunca insere texto como HTML.
"""
import uuid
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain.errors import ConfigurationError, TraceError
from src.domain.models import Chamado, Ticket
from src.ports.trace import TracePort

_PAGINA = Path(__file__).resolve().parent.parent / "web_static" / "index.html"
_HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1", "[::1]"}


class AtenderIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    texto: str | None = Field(default=None, max_length=5000)
    produto: str | None = Field(default=None, max_length=200)
    chamado: str | None = Field(default=None, max_length=40)
    provedor: str | None = Field(default=None, max_length=20)

    @field_validator("texto", "produto", "chamado", "provedor")
    @classmethod
    def _vazio_vira_none(cls, v: str | None) -> str | None:
        return v if v is not None and v.strip() else None


def _host_local(valor: str) -> bool:
    """`valor` e o netloc/Host (com porta opcional); IPv6 vem entre colchetes."""
    host = valor[:valor.index("]") + 1] if valor.startswith("[") and "]" in valor else (
        valor.rsplit(":", 1)[0] if valor.count(":") == 1 else valor)
    return host.lower() in _HOSTS_LOCAIS


def criar_web(chamados: list[Chamado], provedores: list[str], carregar: Callable[[str], Any], trace: TracePort,
              indisponiveis: dict[str, str] | None = None) -> FastAPI:
    """`carregar(provedor)` devolve objeto com .handler, .trace e .chamados (ou levanta ConfigurationError);
    e chamado sob demanda e o resultado e reaproveitado (indexar a base custa uma chamada de embeddings)."""
    app = FastAPI(title="Atendimento de chamados", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sistemas = {}
    trava = Lock()

    @app.middleware("http")
    async def so_local(request: Request, call_next):
        origem = request.headers.get("origin")
        if not _host_local(request.headers.get("host", "")) or (
                origem and not _host_local(urlparse(origem).netloc)):
            return JSONResponse({"detail": "acesso permitido apenas a partir de localhost"}, status_code=403)
        return await call_next(request)

    def sistema(provedor: str) -> Any:
        with trava:
            if provedor not in app.state.sistemas:
                app.state.sistemas[provedor] = carregar(provedor)
            return app.state.sistemas[provedor]

    @app.get("/", response_class=HTMLResponse)
    def pagina() -> str:
        return _PAGINA.read_text(encoding="utf-8")

    @app.get("/api/config")
    def config() -> dict[str, Any]:
        return {"provedores": provedores, "indisponiveis": indisponiveis or {},
                "chamados": [{"id": c.id, "produto": c.produto, "resumo": c.texto[:90]} for c in chamados]}

    @app.post("/api/atender")
    def atender(corpo: AtenderIn) -> dict[str, Any]:
        if (corpo.texto is None) == (corpo.chamado is None):
            raise HTTPException(422, "informe exatamente uma fonte: texto livre ou chamado da base")
        provedor = corpo.provedor or (provedores[0] if len(provedores) == 1 else None)
        if provedor not in provedores:
            raise HTTPException(422, "escolha um provedor: " + ", ".join(provedores))
        excluir: frozenset[str] = frozenset()
        if corpo.chamado is not None:
            c = next((x for x in chamados if x.id == corpo.chamado), None)
            if c is None:
                raise HTTPException(404, f"chamado {corpo.chamado!r} não existe na base")
            ticket = Ticket(id=c.id, texto=c.texto, produto=c.produto, tipo_cliente=c.tipo_cliente,
                            vendedor=c.vendedor, tipo_vendedor=c.tipo_vendedor,
                            categoria_informada=c.categoria_informada)
            excluir = frozenset({c.id})          # o proprio registro nao pode ser evidencia de si mesmo
        else:
            ticket = Ticket(id=f"WEB-{uuid.uuid4().hex[:8]}", texto=corpo.texto or "", produto=corpo.produto)
        try:
            sis = sistema(provedor)
        except ConfigurationError as e:
            raise HTTPException(503, str(e)) from e
        resultado = sis.handler.handle(ticket, excluir)
        try:
            eventos = [e for e in sis.trace.read(ticket.id) if e.execucao == resultado.execucao]
        except TraceError:
            eventos = []
        return {**resultado.model_dump(mode="json"), "trace": [e.model_dump(mode="json") for e in eventos]}

    @app.get("/api/trace/{ticket_id}")
    def ver_trace(ticket_id: str) -> list[dict[str, Any]]:
        try:
            eventos = trace.read(ticket_id)
        except TraceError as e:
            raise HTTPException(500, str(e)) from e
        if not eventos:
            raise HTTPException(404, f"nenhum trace para o chamado {ticket_id!r}")
        ultima = eventos[-1].execucao
        return [e.model_dump(mode="json") for e in eventos if e.execucao == ultima]

    return app
