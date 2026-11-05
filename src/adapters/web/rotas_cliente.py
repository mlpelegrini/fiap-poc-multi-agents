"""Rotas do cliente (/help, /help/pedidos). Cada rota so valida a entrada, chama CASOS DE USO e renderiza;
a posse dos dados e garantida pelos casos de uso (toda consulta leva o cliente_id da sessao)."""
import logging
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from src.adapters.sse import parse_last_event_id, stream_eventos
from src.adapters.web import apresentacao as ap
from src.adapters.web.sessao import Assinador
from src.domain.atendimento import Cliente, StatusAtendimento, StatusPedido, TransicaoInvalida
from src.domain.errors import (AtendimentoNaoEncontrado, AtendimentoOcupado, ClienteNaoEncontrado, ConflitoDeVersao,
                               PedidoNaoEncontrado)
from src.ports.eventos import TIPOS_DO_CLIENTE

log = logging.getLogger(__name__)
COOKIE = "qc_cliente"
VALIDADE_SESSAO_S = 8 * 3600
LIMITE_CORPO = 32 * 1024


class NaoAutenticado(Exception):
    pass


async def ler_formulario(request: Request) -> dict[str, str]:
    """application/x-www-form-urlencoded sem dependencia de multipart; corpo limitado."""
    if int(request.headers.get("content-length") or 0) > LIMITE_CORPO:
        raise ValueError("corpo grande demais")
    corpo = await request.body()
    if len(corpo) > LIMITE_CORPO:
        raise ValueError("corpo grande demais")
    return {k: v[-1] for k, v in parse_qs(corpo.decode("utf-8", errors="replace"), keep_blank_values=True).items()}


def registrar_rotas_cliente(app: FastAPI, servico: Any, assinador: Assinador, templates: Jinja2Templates, *,
                            cookie_seguro: bool, sse_espera: float) -> None:
    templates.env.globals["ap"] = ap                 # visivel tambem dentro de macros importados
    templates.env.filters["data_br"] = ap.data_br
    templates.env.filters["data_curta"] = ap.data_curta

    def render(request: Request, nome: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        r = templates.TemplateResponse(request, nome, ctx, status_code=status)
        r.headers["Cache-Control"] = "no-store"
        return r

    def erro_fragmento(request: Request, mensagem: str, status: int) -> HTMLResponse:
        r = render(request, "_erro.html", status, mensagem=mensagem)
        r.headers["HX-Retarget"] = "#erro-envio"
        r.headers["HX-Reswap"] = "innerHTML"
        return r

    def cliente_atual(request: Request) -> Cliente:
        cid = assinador.verificar(request.cookies.get(COOKIE))
        if cid is None:
            raise NaoAutenticado
        try:
            return servico.identificar.executar(cid)
        except ClienteNaoEncontrado as e:
            raise NaoAutenticado from e

    @app.exception_handler(NaoAutenticado)
    async def _nao_autenticado(request: Request, _e: Exception) -> Response:
        if request.method == "GET" and "hx-request" not in request.headers:
            return RedirectResponse("/help/entrar", status_code=303)
        return Response("Sessão expirada. Entre novamente.", status_code=401, headers={"HX-Redirect": "/help/entrar"})

    async def _nao_encontrado(request: Request, _e: Exception) -> Response:
        # mesma resposta para "nao existe" e "e de outro cliente": nada revela a existencia do recurso
        return render(request, "erro.html", 404, cliente=None, titulo="Não encontrado",
                      texto="Não encontramos o que você procurou.")

    app.add_exception_handler(AtendimentoNaoEncontrado, _nao_encontrado)
    app.add_exception_handler(PedidoNaoEncontrado, _nao_encontrado)

    @app.get("/")
    def raiz() -> Response:
        return RedirectResponse("/help", status_code=307)

    # ---------- entrada / saida ----------
    @app.get("/help/entrar", response_class=HTMLResponse)
    def entrar_pagina(request: Request) -> Response:
        return render(request, "entrar.html", clientes=servico.listar_clientes.executar(), erro=None, cliente=None)

    @app.post("/help/entrar")
    async def entrar(request: Request) -> Response:
        form = await ler_formulario(request)
        try:
            c = await run_in_threadpool(servico.identificar.executar, form.get("cliente_id", ""))
        except ClienteNaoEncontrado:
            return render(request, "entrar.html", 422, clientes=servico.listar_clientes.executar(),
                          erro="Escolha um cliente da lista.", cliente=None)
        r = RedirectResponse("/help", status_code=303)
        r.set_cookie(COOKIE, assinador.assinar(c.id, VALIDADE_SESSAO_S), max_age=VALIDADE_SESSAO_S, path="/help",
                     httponly=True, samesite="strict", secure=cookie_seguro)
        return r

    @app.post("/help/sair")
    def sair() -> Response:
        r = RedirectResponse("/help/entrar", status_code=303)
        r.delete_cookie(COOKIE, path="/help")
        return r

    # ---------- pagina principal ----------
    def visao_conversa(a: Any, msgs: list[Any]) -> dict[str, Any]:
        return {"mensagens": [ap.visao_mensagem(m) for m in msgs], "status_rotulo": ap.STATUS_ATENDIMENTO[a.status],
                "digitando": a.status is StatusAtendimento.EM_PROCESSAMENTO,
                "em_analise_humana": a.status is StatusAtendimento.AGUARDANDO_OPERADOR,
                "encerrado": a.status is StatusAtendimento.ENCERRADO}

    def contexto_chat(cliente: Cliente, atendimento_id: str, atalho_chave: str | None = None,
                      primeira: dict[str, str] | None = None) -> dict[str, Any]:
        a, msgs = servico.obter.executar(cliente.id, atendimento_id)
        pedido = None
        if a.pedido_id:
            pedido = next((p for p in servico.listar_pedidos.executar(cliente.id) if p.id == a.pedido_id), None)
        atalho = ap.atalho_por_chave(atalho_chave)
        return {"cliente": cliente, "atendimento": a, "pedido": pedido, "primeira": primeira,
                **visao_conversa(a, msgs), "atalho_chave": atalho_chave if atalho else None,
                "texto_inicial": atalho[1] if atalho else ""}

    def meus_atendimentos(cliente: Cliente) -> list[Any]:
        """Atendimentos com conversa (os vazios, abertos so por clicar num pedido, ficam de fora)."""
        return [r for r in servico.listar_atendimentos.executar(cliente.id) if r.total_mensagens > 0]

    def lista_viva(cliente: Cliente) -> dict[str, Any]:
        """Respostas parciais (htmx) levam a lista junto, para ela refletir a conversa sem recarregar a pagina."""
        return {"atendimentos": meus_atendimentos(cliente), "oob_lista": True}

    @app.get("/help", response_class=HTMLResponse)
    def help_pagina(request: Request, atendimento: str | None = None, atalho: str | None = None) -> Response:
        cliente = cliente_atual(request)
        pedidos = sorted(servico.listar_pedidos.executar(cliente.id), key=lambda p: (p.data_compra, p.id), reverse=True)
        ctx: dict[str, Any] = {"cliente": cliente, "pedidos": pedidos[:8], "total_pedidos": len(pedidos),
                               "atalhos": ap.ATALHOS, "chat": None, "pedido_selecionado": None,
                               "atendimentos": meus_atendimentos(cliente)}
        if atendimento:
            chat = contexto_chat(cliente, atendimento, atalho)            # 404 se nao for do cliente
            ctx.update(chat)                       # o parcial _chat.html le as chaves no nivel superior
            ctx["chat"], ctx["pedido_selecionado"] = chat, chat["atendimento"].pedido_id
        return render(request, "help.html", **ctx)

    @app.post("/help/atendimentos")
    async def iniciar_atendimento(request: Request) -> Response:
        cliente = cliente_atual(request)
        form = await ler_formulario(request)
        pedido_id = form.get("pedido_id") or None
        atalho = form.get("atalho") if form.get("atalho") in ap.ATALHOS else None
        texto = (form.get("texto") or "").strip()
        if len(texto) > ap.MAX_TEXTO:
            return erro_fragmento(request, "A mensagem é longa demais. Resuma ou divida em partes.", 422)
        a = await run_in_threadpool(servico.iniciar.executar, cliente.id, pedido_id)   # PedidoNaoEncontrado -> 404
        destino = f"/help?atendimento={a.id}" + (f"&atalho={atalho}" if atalho and not texto else "")
        if "hx-request" in request.headers:
            primeira = {"texto": texto, "atalho": atalho or ""} if texto else None
            ctx = await run_in_threadpool(contexto_chat, cliente, a.id, atalho if not texto else None, primeira)
            r = render(request, "_chat.html", **ctx, **await run_in_threadpool(lista_viva, cliente))
            r.headers["HX-Push-Url"] = f"/help?atendimento={a.id}"
            return r
        return RedirectResponse(destino, status_code=303)

    # ---------- conversa ----------
    @app.get("/help/atendimentos/{atendimento_id}/conversa", response_class=HTMLResponse)
    def conversa(request: Request, atendimento_id: str) -> Response:
        cliente = cliente_atual(request)
        a, msgs = servico.obter.executar(cliente.id, atendimento_id)
        return render(request, "_conversa.html", atendimento=a, **visao_conversa(a, msgs), **lista_viva(cliente))

    @app.post("/help/atendimentos/{atendimento_id}/mensagens")
    async def enviar_mensagem(request: Request, atendimento_id: str) -> Response:
        cliente = cliente_atual(request)
        form = await ler_formulario(request)
        texto = (form.get("texto") or "").strip()
        if not texto:
            return erro_fragmento(request, "Escreva uma mensagem antes de enviar.", 422)
        if len(texto) > ap.MAX_TEXTO:
            return erro_fragmento(request, "A mensagem é longa demais. Resuma ou divida em partes.", 422)
        atalho = ap.atalho_por_chave(form.get("atalho"))
        try:
            await run_in_threadpool(servico.enviar.executar, cliente.id, atendimento_id, texto,
                                    atalho[0] if atalho else None)
        except AtendimentoOcupado:
            return erro_fragmento(request, "Ainda estamos analisando a mensagem anterior. Aguarde a resposta.", 409)
        except TransicaoInvalida:
            return erro_fragmento(request, "Esta conversa está encerrada. Reabra para continuar.", 409)
        a, msgs = await run_in_threadpool(servico.obter.executar, cliente.id, atendimento_id)
        return render(request, "_conversa.html", atendimento=a, limpar_erro=True, **visao_conversa(a, msgs),
                      **await run_in_threadpool(lista_viva, cliente))

    @app.post("/help/atendimentos/{atendimento_id}/reabrir")
    async def reabrir(request: Request, atendimento_id: str) -> Response:
        cliente = cliente_atual(request)
        try:
            await run_in_threadpool(servico.reabrir.executar, cliente.id, atendimento_id)
        except (TransicaoInvalida, ConflitoDeVersao):
            return erro_fragmento(request, "Não foi possível reabrir esta conversa agora.", 409)
        if "hx-request" in request.headers:
            a, msgs = await run_in_threadpool(servico.obter.executar, cliente.id, atendimento_id)
            return render(request, "_conversa.html", atendimento=a, limpar_erro=True, **visao_conversa(a, msgs),
                          **await run_in_threadpool(lista_viva, cliente))
        return RedirectResponse(f"/help?atendimento={atendimento_id}", status_code=303)

    @app.get("/help/atendimentos/{atendimento_id}/eventos")
    async def eventos(request: Request, atendimento_id: str) -> Response:
        cliente = cliente_atual(request)
        await run_in_threadpool(servico.obter.executar, cliente.id, atendimento_id)   # dono ou 404, antes de abrir o fluxo
        ultimo = parse_last_event_id(request.headers.get("last-event-id"))
        return StreamingResponse(
            stream_eventos(servico.eventos, request, atendimento_id, TIPOS_DO_CLIENTE, ultimo, sse_espera),
            media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------- pedidos ----------
    @app.get("/help/pedidos", response_class=HTMLResponse)
    def pedidos_pagina(request: Request, status: str | None = None) -> Response:
        cliente = cliente_atual(request)
        filtro = StatusPedido(status) if status in {s.value for s in StatusPedido} else None
        pedidos = sorted(servico.listar_pedidos.executar(cliente.id, filtro), key=lambda p: (p.data_compra, p.id),
                         reverse=True)
        return render(request, "pedidos.html", cliente=cliente, pedidos=pedidos, filtro=filtro)

    @app.get("/help/pedidos/{pedido_id}/rastreio", response_class=HTMLResponse)
    def rastreio(request: Request, pedido_id: str) -> Response:
        cliente = cliente_atual(request)
        r = servico.rastreio.executar(cliente.id, pedido_id)            # PedidoNaoEncontrado -> 404 identico
        if "hx-request" in request.headers:
            return render(request, "_rastreio.html", rastreio=r)
        return render(request, "rastreio.html", cliente=cliente, rastreio=r)
