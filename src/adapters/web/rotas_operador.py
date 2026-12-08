"""Rotas do operador (/operador). Credencial propria (env), cookie proprio restrito a /operador e assinado com outra
finalidade: a sessao do cliente nunca abre este painel e a do operador nunca abre o /help. O operador ve todos os
atendimentos e o trace completo; as acoes de decisao (HITL) entram no M8."""
import logging
from typing import Any
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from src.adapters.sse import parse_last_event_id, stream_eventos
from src.adapters.web import apresentacao_operador as apo
from src.adapters.web.credencial_operador import CredenciaisOperador, LimitadorDeTentativas
from src.adapters.web.rotas_cliente import ler_formulario
from src.adapters.web.sessao import Assinador
from src.domain.area import Area
from src.domain.atendimento import Modo, StatusAtendimento
from src.domain.errors import AcaoNaoPermitida, AtendimentoNaoEncontrado, ConflitoDeVersao

log = logging.getLogger(__name__)
COOKIE = "qc_operador"
CAMINHO = "/operador"
VALIDADE_SESSAO_S = 4 * 3600
ACOES = frozenset({"aprovar", "editar", "rejeitar", "assumir", "responder", "devolver", "encerrar"})
AVISO_INDISPONIVEL = ("O painel do operador não está configurado. Defina OPERADOR_USUARIO e OPERADOR_SENHA "
                      "(senha com ao menos 8 caracteres) no ambiente ou no arquivo .env e reinicie o serviço "
                      "(veja .env.example).")


class OperadorNaoAutenticado(Exception):
    pass


class PainelIndisponivel(Exception):
    pass


def filtros_da_fila(params: Any) -> dict[str, Any]:
    """Filtros vindos da URL, validados contra listas fechadas: valor desconhecido e ignorado (nunca vira consulta)."""
    status = params.get("status")
    modo = params.get("modo")
    area = params.get("area")
    return {
        "status": StatusAtendimento(status) if status in {s.value for s in StatusAtendimento} else None,
        "modo": Modo(modo) if modo in {m.value for m in Modo} else None,
        "area": area if area in {a.value for a in Area} else None,
        "busca": (params.get("busca") or "").strip()[:80] or None,
        "so_pendentes": params.get("pendentes") == "1",
    }


def query_dos_filtros(f: dict[str, Any]) -> str:
    q = {"status": f["status"].value if f["status"] else "", "modo": f["modo"].value if f["modo"] else "",
         "area": f["area"] or "", "busca": f["busca"] or "", "pendentes": "1" if f["so_pendentes"] else ""}
    return urlencode({k: v for k, v in q.items() if v})


def registrar_rotas_operador(app: FastAPI, servico: Any, assinador: Assinador, credenciais: CredenciaisOperador | None,
                             templates: Jinja2Templates, *, cookie_seguro: bool, sse_espera: float) -> None:
    templates.env.globals["apo"] = apo
    limitador = LimitadorDeTentativas()

    def render(request: Request, nome: str, status: int = 200, **ctx: Any) -> HTMLResponse:
        r = templates.TemplateResponse(request, nome, ctx, status_code=status)
        r.headers["Cache-Control"] = "no-store"
        return r

    def operador_atual(request: Request) -> str:
        if credenciais is None:
            raise PainelIndisponivel
        quem = assinador.verificar(request.cookies.get(COOKIE))
        if quem is None or quem != credenciais.usuario:      # credencial trocada invalida sessoes antigas
            raise OperadorNaoAutenticado
        return quem

    @app.exception_handler(PainelIndisponivel)
    async def _indisponivel(request: Request, _e: Exception) -> Response:
        return render(request, "op_indisponivel.html", 503, operador=None, aviso=AVISO_INDISPONIVEL)

    @app.exception_handler(OperadorNaoAutenticado)
    async def _nao_autenticado(request: Request, _e: Exception) -> Response:
        if request.method == "GET" and "hx-request" not in request.headers:
            return RedirectResponse(f"{CAMINHO}/entrar", status_code=303)
        return Response("Sessão expirada. Entre novamente.", status_code=401, headers={"HX-Redirect": f"{CAMINHO}/entrar"})

    async def _nao_encontrado(request: Request, _e: Exception) -> Response:
        if request.url.path.startswith(CAMINHO):
            return render(request, "op_erro.html", 404, operador=None, titulo="Atendimento não encontrado",
                          texto="Não existe atendimento com este protocolo.")
        return render(request, "erro.html", 404, cliente=None, titulo="Não encontrado",
                      texto="Não encontramos o que você procurou.")
    # o handler do cliente (rotas_cliente) cobre /help; este cobre /operador para a mesma excecao
    app.add_exception_handler(AtendimentoNaoEncontrado, _nao_encontrado)

    # ---------- entrada / saida ----------
    @app.get(f"{CAMINHO}/entrar", response_class=HTMLResponse)
    def entrar_pagina(request: Request) -> Response:
        if credenciais is None:
            raise PainelIndisponivel
        return render(request, "op_entrar.html", operador=None, erro=None)

    @app.post(f"{CAMINHO}/entrar")
    async def entrar(request: Request) -> Response:
        if credenciais is None:
            raise PainelIndisponivel
        origem = request.client.host if request.client else "?"
        if limitador.bloqueado(origem):
            return render(request, "op_entrar.html", 429, operador=None,
                          erro="Muitas tentativas. Aguarde alguns minutos e tente de novo.")
        form = await ler_formulario(request)
        if not credenciais.conferir(form.get("usuario", ""), form.get("senha", "")):
            limitador.falhou(origem)
            log.warning("tentativa de login do operador recusada (origem %s)", origem)
            return render(request, "op_entrar.html", 401, operador=None, erro="Usuário ou senha inválidos.")
        limitador.limpar(origem)
        r = RedirectResponse(CAMINHO, status_code=303)
        r.set_cookie(COOKIE, assinador.assinar(credenciais.usuario, VALIDADE_SESSAO_S), max_age=VALIDADE_SESSAO_S,
                     path=CAMINHO, httponly=True, samesite="strict", secure=cookie_seguro)
        return r

    @app.post(f"{CAMINHO}/sair")
    def sair() -> Response:
        r = RedirectResponse(f"{CAMINHO}/entrar", status_code=303)
        r.delete_cookie(COOKIE, path=CAMINHO)
        return r

    # ---------- fila ----------
    def contexto_fila(f: dict[str, Any]) -> dict[str, Any]:
        linhas = servico.fila.executar(**f)
        return {"linhas": linhas, "filtros": f, "query": query_dos_filtros(f)}

    @app.get(CAMINHO, response_class=HTMLResponse)
    def fila_pagina(request: Request) -> Response:
        quem = operador_atual(request)
        ctx = contexto_fila(filtros_da_fila(request.query_params))
        return render(request, "op_fila.html", operador=quem, status_opcoes=apo.STATUS, modo_opcoes=apo.MODO,
                      area_opcoes=[a.value for a in Area], **ctx)

    @app.get(f"{CAMINHO}/fila", response_class=HTMLResponse)
    def fila_fragmento(request: Request) -> Response:
        operador_atual(request)
        return render(request, "_op_fila.html", **contexto_fila(filtros_da_fila(request.query_params)))

    @app.get(f"{CAMINHO}/pendentes")
    async def pendentes(request: Request) -> Response:
        """Atendimentos que precisam de um humano agora (aguardando operador ou com proposta retida). Alimenta o
        aviso do painel (operador.js); so dados minimos, sem HTML."""
        operador_atual(request)
        linhas = await run_in_threadpool(lambda: servico.fila.executar(so_pendentes=True))
        itens = [{"id": l.id, "cliente": l.cliente_nome, "pedido": l.pedido_produto} for l in linhas]
        return JSONResponse({"total": len(itens), "itens": itens}, headers={"Cache-Control": "no-store"})

    @app.get(f"{CAMINHO}/eventos")
    async def eventos_gerais(request: Request) -> Response:
        operador_atual(request)
        ultimo = parse_last_event_id(request.headers.get("last-event-id"))
        return StreamingResponse(stream_eventos(servico.eventos, request, None, None, ultimo, sse_espera),
                                 media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------- atendimento ----------
    def contexto_detalhe(atendimento_id: str, quem: str) -> dict[str, Any]:
        d = servico.detalhar.executar(atendimento_id)              # AtendimentoNaoEncontrado -> 404
        return {"eu": quem, "d": d, "atendimento": d.atendimento, "cliente": d.cliente, "pedido": d.pedido,
                "mensagens": [apo.visao_mensagem(m) for m in d.mensagens], "proposta": apo.visao_proposta(d.proposta),
                "acoes": [apo.visao_acao(a) for a in d.acoes], "grupos": apo.grupos_do_trace(d.eventos),
                "diagrama": d.diagrama, "status_rotulo": apo.STATUS[d.atendimento.status],
                "modo_rotulo": apo.MODO[d.atendimento.modo]}

    @app.get(f"{CAMINHO}/atendimentos/{{atendimento_id}}", response_class=HTMLResponse)
    async def detalhe(request: Request, atendimento_id: str) -> Response:
        quem = operador_atual(request)
        ctx = await run_in_threadpool(contexto_detalhe, atendimento_id, quem)
        return render(request, "op_atendimento.html", operador=quem, **ctx)

    @app.get(f"{CAMINHO}/atendimentos/{{atendimento_id}}/painel", response_class=HTMLResponse)
    async def painel(request: Request, atendimento_id: str) -> Response:
        quem = operador_atual(request)
        return render(request, "_op_painel.html", **await run_in_threadpool(contexto_detalhe, atendimento_id, quem))

    @app.get(f"{CAMINHO}/atendimentos/{{atendimento_id}}/eventos")
    async def eventos_do_atendimento(request: Request, atendimento_id: str) -> Response:
        operador_atual(request)
        ultimo = parse_last_event_id(request.headers.get("last-event-id"))
        return StreamingResponse(stream_eventos(servico.eventos, request, atendimento_id, None, ultimo, sse_espera),
                                 media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------- decisoes do operador (HITL) ----------
    def executar_acao(quem: str, atendimento_id: str, acao: str, f: dict[str, str]) -> None:
        a, j = servico.acoes, f.get("justificativa", "")
        if acao == "aprovar":
            a.aprovar(quem, atendimento_id, j)
        elif acao == "editar":
            a.editar(quem, atendimento_id, j, f.get("texto", ""))
        elif acao == "rejeitar":
            a.rejeitar(quem, atendimento_id, j, f.get("orientacao", ""))        # reexecuta o fluxo (leva alguns segundos)
        elif acao == "assumir":
            a.assumir(quem, atendimento_id, j)
        elif acao == "responder":
            a.responder(quem, atendimento_id, f.get("texto", ""), j or None)
        elif acao == "devolver":
            a.devolver(quem, atendimento_id, j)
        else:
            a.encerrar(quem, atendimento_id, j)

    def erro_acao(request: Request, mensagem: str) -> HTMLResponse:
        r = render(request, "_erro.html", 409, mensagem=mensagem)
        r.headers["HX-Retarget"] = "#erro-acao"
        r.headers["HX-Reswap"] = "innerHTML"
        return r

    @app.post(f"{CAMINHO}/atendimentos/{{atendimento_id}}/acoes/{{acao}}")
    async def acao_do_operador(request: Request, atendimento_id: str, acao: str) -> Response:
        quem = operador_atual(request)
        if acao not in ACOES:
            return render(request, "op_erro.html", 404, operador=quem, titulo="Ação desconhecida", texto="Essa ação não existe.")
        try:
            form = await ler_formulario(request)
        except ValueError:
            return erro_acao(request, "O formulário é grande demais.")
        try:
            await run_in_threadpool(executar_acao, quem, atendimento_id, acao, form)
        except AcaoNaoPermitida as e:
            return erro_acao(request, str(e))
        except ConflitoDeVersao:
            return erro_acao(request, "O atendimento foi alterado por outra pessoa ou pelo sistema. "
                                      "O painel foi atualizado; confira e tente de novo.")
        if "hx-request" in request.headers:
            return render(request, "_op_painel.html", **await run_in_threadpool(contexto_detalhe, atendimento_id, quem))
        return RedirectResponse(f"{CAMINHO}/atendimentos/{atendimento_id}", status_code=303)
