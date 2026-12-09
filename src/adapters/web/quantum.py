"""Servico web Quantum Commerce (fase 2): monta a aplicacao FastAPI com seguranca, estaticos, templates e rotas."""
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from src.adapters.web.credencial_operador import CredenciaisOperador
from src.adapters.web.rotas_api import registrar_rotas_api
from src.adapters.web.rotas_cliente import registrar_rotas_cliente
from src.adapters.web.rotas_operador import registrar_rotas_operador
from src.adapters.web.seguranca import HOSTS_LOCAIS, SegurancaMiddleware
from src.adapters.web.sessao import Assinador

_AQUI = Path(__file__).resolve().parent


def criar_app_quantum(servico: Any, segredo: str, *, hosts_permitidos: frozenset[str] = HOSTS_LOCAIS,
                      cookie_seguro: bool = False, sse_espera: float = 15.0,
                      operador: CredenciaisOperador | None = None,
                      prontidao: Callable[[], bool] = lambda: True, api_token: str | None = None) -> FastAPI:
    """`servico` expoe os casos de uso (ver `bootstrap.Servico`); a web nao conhece repositorios nem agentes.
    `operador=None` deixa /operador indisponivel (503 com a instrucao de configurar); nunca ha credencial padrao.
    `prontidao` diz se o servico pode receber trafego (banco acessivel); o indice ja foi carregado antes de a app
    existir, entao uma app no ar ja tem a base de conhecimento pronta."""
    app = FastAPI(title="Quantum Commerce", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SegurancaMiddleware, hosts_permitidos=hosts_permitidos)
    app.mount("/static", StaticFiles(directory=_AQUI / "static"), name="static")
    templates = Jinja2Templates(directory=_AQUI / "templates")     # autoescape ligado para .html
    registrar_rotas_cliente(app, servico, Assinador(segredo, "cliente"), templates, cookie_seguro=cookie_seguro,
                            sse_espera=sse_espera)
    registrar_rotas_operador(app, servico, Assinador(segredo, "operador"), operador, templates,
                             cookie_seguro=cookie_seguro, sse_espera=sse_espera)
    registrar_rotas_api(app, servico, api_token)
    registrar_sondas(app, prontidao)
    return app


SEM_CACHE = {"Cache-Control": "no-store"}


def registrar_sondas(app: FastAPI, prontidao: Callable[[], bool]) -> None:
    """Sondas do load balancer/ECS. Respostas minimas: nunca expoem o motivo da falha (pode conter DSN/segredo)."""
    @app.get("/health/live", include_in_schema=False)
    async def vivo() -> JSONResponse:
        return JSONResponse({"status": "ok"}, headers=SEM_CACHE)

    @app.get("/health/ready", include_in_schema=False)
    async def pronto() -> JSONResponse:
        try:
            ok = bool(await run_in_threadpool(prontidao))
        except Exception:                            # noqa: BLE001 - qualquer falha = fora do balanceamento
            ok = False
        if ok:
            return JSONResponse({"status": "pronto"}, headers=SEM_CACHE)
        return JSONResponse({"status": "indisponivel"}, status_code=503, headers=SEM_CACHE)
