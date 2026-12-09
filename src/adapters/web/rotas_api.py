"""API JSON autenticada por token: expoe o contrato atender() para o front/app.py (Streamlit) e para a esteira.

Autenticacao por `Authorization: Bearer <API_ATENDER_TOKEN>` (sem cookie, por isso fora da checagem de origem do
middleware). Sem token configurado, a rota fica indisponivel (503); nunca ha token padrao.
"""
import hmac
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from src.adapters.atender import MAX_TEXTO, atender

SEM_CACHE = {"Cache-Control": "no-store"}


class PedidoAtender(BaseModel):
    texto: str = Field(min_length=1, max_length=MAX_TEXTO)
    categoria: str | None = Field(default=None, max_length=64)


def _token_valido(request: Request, esperado: str) -> bool:
    tipo, _, valor = request.headers.get("authorization", "").partition(" ")
    return tipo.lower() == "bearer" and hmac.compare_digest(valor.encode(), esperado.encode())


def registrar_rotas_api(app: FastAPI, servico: Any, api_token: str | None) -> None:
    @app.post("/api/atender", include_in_schema=False)
    async def api_atender(request: Request) -> JSONResponse:
        if not api_token:
            return JSONResponse({"detail": "API indisponível: defina API_ATENDER_TOKEN."}, status_code=503,
                                headers=SEM_CACHE)
        if not _token_valido(request, api_token):
            return JSONResponse({"detail": "token ausente ou inválido"}, status_code=401,
                                headers={**SEM_CACHE, "WWW-Authenticate": "Bearer"})
        try:  # o corpo so e lido depois do token: sem credencial, nada do pedido e processado
            pedido = PedidoAtender.model_validate(await request.json())
        except (ValueError, ValidationError):
            return JSONResponse({"detail": f"corpo inválido: use {{\"texto\": ... (1 a {MAX_TEXTO} caracteres), "
                                           "\"categoria\": opcional}"}, status_code=422, headers=SEM_CACHE)
        try:
            resultado = await run_in_threadpool(atender, servico.sistema.handler, pedido.texto, pedido.categoria,
                                                getattr(servico, "versoes", {}))
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=422, headers=SEM_CACHE)
        return JSONResponse(resultado, headers=SEM_CACHE)
