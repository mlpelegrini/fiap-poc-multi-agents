"""Servico web Quantum Commerce (fase 2): monta a aplicacao FastAPI com seguranca, estaticos, templates e rotas."""
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.adapters.web.credencial_operador import CredenciaisOperador
from src.adapters.web.rotas_cliente import registrar_rotas_cliente
from src.adapters.web.rotas_operador import registrar_rotas_operador
from src.adapters.web.seguranca import HOSTS_LOCAIS, SegurancaMiddleware
from src.adapters.web.sessao import Assinador

_AQUI = Path(__file__).resolve().parent


def criar_app_quantum(servico: Any, segredo: str, *, hosts_permitidos: frozenset[str] = HOSTS_LOCAIS,
                      cookie_seguro: bool = False, sse_espera: float = 15.0,
                      operador: CredenciaisOperador | None = None) -> FastAPI:
    """`servico` expoe os casos de uso (ver `bootstrap.Servico`); a web nao conhece repositorios nem agentes.
    `operador=None` deixa /operador indisponivel (503 com a instrucao de configurar); nunca ha credencial padrao."""
    app = FastAPI(title="Quantum Commerce", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SegurancaMiddleware, hosts_permitidos=hosts_permitidos)
    app.mount("/static", StaticFiles(directory=_AQUI / "static"), name="static")
    templates = Jinja2Templates(directory=_AQUI / "templates")     # autoescape ligado para .html
    registrar_rotas_cliente(app, servico, Assinador(segredo, "cliente"), templates, cookie_seguro=cookie_seguro,
                            sse_espera=sse_espera)
    registrar_rotas_operador(app, servico, Assinador(segredo, "operador"), operador, templates,
                             cookie_seguro=cookie_seguro, sse_espera=sse_espera)
    return app
