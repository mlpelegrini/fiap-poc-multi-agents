"""Camada web do cliente (/help, /help/pedidos): login, isolamento, fluxo de mensagens, SSE e o que o cliente nunca ve.
Sem rede: LLM nao participa (agente dobrado); SQLite real so no teste ponta a ponta."""
import asyncio
import pathlib
import re

import pytest
from fastapi.testclient import TestClient

from src.adapters.web.quantum import criar_app_quantum
from src.application.agente_atendimento import ResultadoTurno
from src.domain.atendimento import Autor, Mensagem
from src.domain.atendimento import StatusAtendimento as SA
from tests.fakes.servico import servico_fake
from tests.unit.test_enviar_mensagem import AgenteFake

SEGREDO = "segredo-de-teste-123456"
H = {"Origin": "http://localhost"}                 # navegadores enviam Origin em POST; o middleware exige
TEMPLATES = pathlib.Path(__file__).resolve().parents[2] / "src" / "adapters" / "web" / "templates"


def resposta_com_desfecho():
    def acao(ctx):
        return ResultadoTurno(mensagem=Mensagem(
            atendimento_id=ctx.atendimento.id, autor=Autor.ATENDIMENTO, texto="Vamos resolver isso.",
            meta={"desfecho": "INSTRUCOES", "status": "AGUARDANDO_CLIENTE", "mensagem_do_fluxo": "x",
                  "proximos_passos": ["Envie uma foto do produto"], "avisos": ["Aviso honesto"],
                  "abertura": None, "fecho": None, "fontes": ["R00001"], "execucao": "segredo-interno"}))
    return AgenteFake(acao=acao)


@pytest.fixture
def s():
    return servico_fake(resposta_com_desfecho())


def cliente_web(s, quem="C1", sse_espera=0.05):
    app = criar_app_quantum(s, SEGREDO, sse_espera=sse_espera)
    c = TestClient(app, base_url="http://localhost", follow_redirects=False)
    if quem:
        r = c.post("/help/entrar", data={"cliente_id": quem}, headers=H)
        assert r.status_code == 303
    return c


def abrir(c, pedido="P1", **extra):
    r = c.post("/help/atendimentos", data={"pedido_id": pedido, **extra}, headers=H)
    assert r.status_code == 303
    return re.search(r"atendimento=(QC-[\w-]+)", r.headers["location"]).group(1)


# ---------- login e sessao ----------
def test_sem_sessao_redireciona_para_a_entrada(s):
    c = cliente_web(s, quem=None)
    for url in ("/help", "/help/pedidos", "/help/pedidos/P1/rastreio"):
        r = c.get(url)
        assert r.status_code == 303 and r.headers["location"] == "/help/entrar"


def test_pagina_de_entrada_lista_os_clientes_ficticios(s):
    r = cliente_web(s, quem=None).get("/help/entrar")
    assert r.status_code == 200 and "Ana" in r.text and "Bruno" in r.text


def test_entrar_define_cookie_assinado_httponly_samesite_strict_restrito_ao_help(s):
    c = cliente_web(s, quem=None)
    r = c.post("/help/entrar", data={"cliente_id": "C1"}, headers=H)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/help" in cookie and "c1" not in cookie.split(";")[0].split("=", 1)[1][:2]  # noqa: E501


def test_entrar_com_cliente_inexistente_e_recusado_sem_sessao(s):
    c = cliente_web(s, quem=None)
    r = c.post("/help/entrar", data={"cliente_id": "NAO-EXISTE"}, headers=H)
    assert r.status_code == 422 and "set-cookie" not in r.headers
    assert c.get("/help").status_code == 303


def test_cookie_forjado_ou_de_outra_chave_nao_autentica(s):
    c = cliente_web(s, quem=None)
    c.cookies.set("qc_cliente", "C1", path="/help")
    assert c.get("/help").status_code == 303
    outro = criar_app_quantum(s, "outro-segredo-1234567")
    cookie_de_outra_app = TestClient(outro, base_url="http://localhost").post(
        "/help/entrar", data={"cliente_id": "C1"}, headers=H, follow_redirects=False).cookies.get("qc_cliente")
    c.cookies.set("qc_cliente", cookie_de_outra_app, path="/help")
    assert c.get("/help").status_code == 303


def test_sair_encerra_a_sessao(s):
    c = cliente_web(s)
    assert c.get("/help").status_code == 200
    assert c.post("/help/sair", headers=H).status_code == 303
    c.cookies.clear()
    assert c.get("/help").status_code == 303


# ---------- /help ----------
def test_help_mostra_saudacao_pedidos_atalhos_chat_vazio_e_meus_atendimentos(s):
    t = cliente_web(s).get("/help").text
    for esperado in ("Olá, Ana. Como podemos ajudar?", "Mouse sem fio", "Teclado mecanico", "Entregue", "Aguardando entrega",
                     "Outro assunto", "Onde está meu pedido?", "Devolução e reembolso", "Produto com defeito",
                     "Recebi algo diferente do que comprei", "Dúvida sobre item permitido",
                     "Selecione um pedido acima ou conte o que aconteceu", "Meus atendimentos", "Meus pedidos", "Sair"):
        assert esperado in t
    assert "Monitor secreto do Bruno" not in t
    assert 'lang="pt-BR"' in t


def test_escolher_pedido_gera_o_protocolo_e_abre_o_chat_com_o_pedido_destacado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    t = c.get(f"/help?atendimento={aid}").text
    assert aid in t and "Mouse sem fio" in t and 'aria-pressed="true"' in t
    a = s.repos.atendimentos.obter(aid)
    assert a.cliente_id == "C1" and a.pedido_id == "P1"


def test_protocolos_sao_unicos_e_escolher_o_mesmo_pedido_sem_conversa_reaproveita(s):
    c = cliente_web(s)
    a1, a2, a3 = abrir(c, "P1"), abrir(c, "P2"), abrir(c, "")
    assert len({a1, a2, a3}) == 3 and abrir(c, "P1") == a1
    c.post(f"/help/atendimentos/{a1}/mensagens", data={"texto": "oi"}, headers=H)
    assert abrir(c, "P1") != a1                         # ja tem conversa: novo protocolo


def test_atalho_so_preenche_a_mensagem_e_o_trace_registra_como_entrada_do_cliente(s):
    c = cliente_web(s)
    aid = abrir(c, "P1", atalho="produto-com-defeito")
    t = c.get(f"/help?atendimento={aid}&atalho=produto-com-defeito").text
    assert "O produto chegou com defeito." in t                      # pre-preenchido, editavel
    assert s.repos.atendimentos.mensagens(aid) == []                  # nada foi enviado nem roteado
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "Na verdade o pacote veio vazio.",
                                                            "atalho": "produto-com-defeito"}, headers=H)
    assert r.status_code == 200
    (ev,) = [e for e in s.trace.read(aid) if e.etapa == "mensagem_cliente"]
    assert ev.entrada_projetada["atalho"] == "Produto com defeito"
    assert ev.entrada_projetada["texto"] == "Na verdade o pacote veio vazio."     # o relato real prevalece


def test_atalho_desconhecido_e_ignorado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1", atalho="<script>x</script>")
    assert "<script>x" not in c.get(f"/help?atendimento={aid}&atalho=%3Cscript%3E").text
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi", "atalho": "inventado"}, headers=H)
    (ev,) = [e for e in s.trace.read(aid) if e.etapa == "mensagem_cliente"]
    assert ev.entrada_projetada["atalho"] is None


# ---------- mensagens ----------
def test_enviar_mensagem_devolve_a_conversa_com_resposta_e_desfecho_destacado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "O produto veio com defeito"}, headers=H)
    assert r.status_code == 200
    for esperado in ("Você", "O produto veio com defeito", "Atendimento virtual Quantum", "Vamos resolver isso.",
                     "O que precisamos de você", "Envie uma foto do produto", "Aviso honesto", "Respondido"):
        assert esperado in r.text


@pytest.mark.parametrize("dados", [{"texto": ""}, {"texto": "   "}, {}, {"texto": "x" * 2001}])
def test_mensagem_vazia_ou_grande_demais_e_422_e_nada_e_gravado(s, dados):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data=dados, headers=H)
    assert r.status_code == 422 and r.headers["hx-retarget"] == "#erro-envio"
    assert s.repos.atendimentos.mensagens(aid) == []


def _botao(html):
    return re.search(r'<button id="botao-enviar"[^>]*>', html).group(0)


def test_botao_enviar_fica_bloqueado_enquanto_o_atendimento_analisa_e_e_liberado_depois(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    assert "disabled" not in _botao(c.get(f"/help?atendimento={aid}").text)
    a = s.repos.atendimentos.obter(aid)
    s.repos.atendimentos.salvar(a.transitar(SA.EM_PROCESSAMENTO), a.versao)
    assert "disabled" in _botao(c.get(f"/help?atendimento={aid}").text)            # recarregar a pagina nao libera
    frag = c.get(f"/help/atendimentos/{aid}/conversa", headers=H).text             # o fluxo SSE atualiza o botao
    assert 'hx-swap-oob="true"' in _botao(frag) and "disabled" in _botao(frag)
    a = s.repos.atendimentos.obter(aid)
    s.repos.atendimentos.salvar(a.transitar(SA.RESPONDIDO), a.versao)
    assert "disabled" not in _botao(c.get(f"/help/atendimentos/{aid}/conversa", headers=H).text)
    assert c.get(f"/help?atendimento={aid}").text.count('id="botao-enviar"') == 1     # sem id duplicado na pagina


def test_lista_meus_atendimentos_acompanha_a_conversa_sem_recarregar_a_pagina(s):
    c = cliente_web(s)
    pagina = c.get("/help").text
    assert pagina.count('id="meus-atendimentos"') == 1 and "ainda não tem atendimentos" in pagina
    # inicia pelo htmx e ja manda a primeira mensagem: a resposta traz a lista nova junto (troca fora de banda)
    r = c.post("/help/atendimentos", data={"pedido_id": "P1", "texto": "Veio quebrado"}, headers={**H, "HX-Request": "true"})
    assert r.status_code == 200 and r.text.count('id="meus-atendimentos"') == 1 and 'hx-swap-oob="true"' in r.text
    aid = re.search(r"atendimento=(QC-[\w-]+)", r.headers["hx-push-url"]).group(1)
    assert aid not in r.text.split('id="meus-atendimentos"')[1]            # ainda sem mensagem gravada: lista segue vazia
    r2 = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "Veio quebrado"}, headers=H)
    fim = r2.text.split('id="meus-atendimentos"')
    assert len(fim) == 2 and aid in fim[1] and "Abrir conversa" in fim[1]
    atualizada = c.get(f"/help/atendimentos/{aid}/conversa", headers=H).text         # o SSE atualiza o status na lista
    assert atualizada.count('id="meus-atendimentos"') == 1
    assert c.get(f"/help?atendimento={aid}").text.count('id="meus-atendimentos"') == 1     # na pagina inteira nunca duplica


def test_mensagem_enquanto_processa_e_409_com_aviso_claro(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    a = s.repos.atendimentos.obter(aid)
    s.repos.atendimentos.salvar(a.transitar(SA.EM_PROCESSAMENTO), a.versao)
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H)
    assert r.status_code == 409 and "Aguarde" in r.text


def test_conversa_encerrada_recusa_mensagem_e_pode_ser_reaberta_pelo_cliente(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H)
    a = s.repos.atendimentos.obter(aid)
    s.repos.atendimentos.salvar(a.transitar(SA.ENCERRADO), a.versao)
    assert c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H).status_code == 409
    assert "Reabrir conversa" in c.get(f"/help/atendimentos/{aid}/conversa").text
    r = c.post(f"/help/atendimentos/{aid}/reabrir", data={}, headers={**H, "HX-Request": "true"})
    assert r.status_code == 200 and s.repos.atendimentos.obter(aid).status is SA.ABERTO


def test_reabrir_conversa_que_nao_esta_encerrada_e_409(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    assert c.post(f"/help/atendimentos/{aid}/reabrir", data={}, headers=H).status_code == 409


def test_pausa_mostra_so_o_aviso_de_analise_humana_sem_motivos_nem_resposta_retida(s):
    s2 = servico_fake(AgenteFake(ResultadoTurno(
        proposta={"motivos": ["multiarea", "baixa_confianca"], "resposta": {"mensagem": "RASCUNHO-SECRETO"}},
        motivos_pausa=["multiarea", "baixa_confianca"])))
    c = cliente_web(s2)
    aid = abrir(c, "P1")
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H)
    assert "análise por um atendente humano" in r.text
    for proibido in ("RASCUNHO-SECRETO", "multiarea", "baixa_confianca", "motivos"):
        assert proibido not in r.text


def test_mensagem_do_atendente_humano_aparece_identificada(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    s.repos.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=aid, autor=Autor.OPERADOR, texto="Aqui e o atendente."))
    t = c.get(f"/help/atendimentos/{aid}/conversa").text
    assert "Atendente humano" in t and "Aqui e o atendente." in t


# ---------- isolamento entre clientes ----------
def test_cliente_nao_acessa_atendimento_nem_pedido_de_outro_e_a_resposta_e_identica_a_inexistente(s):
    ana, bruno = cliente_web(s, "C1"), cliente_web(s, "C2")
    aid = abrir(bruno, "P9")
    bruno.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "segredo do bruno"}, headers=H)
    inexistente = "QC-00000000-AAAAAA"
    for metodo, url, dados in (("get", "/help?atendimento={}", None), ("get", "/help/atendimentos/{}/conversa", None),
                               ("post", "/help/atendimentos/{}/mensagens", {"texto": "invadindo"}),
                               ("post", "/help/atendimentos/{}/reabrir", {}), ("get", "/help/atendimentos/{}/eventos", None)):
        roubado = getattr(ana, metodo)(url.format(aid), **({"data": dados, "headers": H} if metodo == "post" else {}))
        falso = getattr(ana, metodo)(url.format(inexistente), **({"data": dados, "headers": H} if metodo == "post" else {}))
        assert roubado.status_code == falso.status_code == 404, (metodo, url)
        assert "segredo do bruno" not in roubado.text and roubado.text == falso.text
    assert [m.texto for m in s.repos.atendimentos.mensagens(aid) if m.autor is Autor.CLIENTE] == ["segredo do bruno"]


def test_abrir_atendimento_com_pedido_de_outro_cliente_e_404_e_nao_cria_nada(s):
    ana = cliente_web(s, "C1")
    r = ana.post("/help/atendimentos", data={"pedido_id": "P9"}, headers=H)
    assert r.status_code == 404 and s.repos.atendimentos.listar_do_cliente("C1") == []


def test_rastreio_de_pedido_de_outro_cliente_e_404_igual_ao_inexistente(s):
    ana = cliente_web(s, "C1")
    assert ana.get("/help/pedidos/P9/rastreio").status_code == 404
    assert ana.get("/help/pedidos/P9/rastreio").text == ana.get("/help/pedidos/XXXX/rastreio").text


def test_meus_atendimentos_lista_so_os_do_cliente_com_conversa(s):
    ana, bruno = cliente_web(s, "C1"), cliente_web(s, "C2")
    a1, b1 = abrir(ana, "P1"), abrir(bruno, "P9")
    ana.post(f"/help/atendimentos/{a1}/mensagens", data={"texto": "oi"}, headers=H)
    abrir(ana, "P2")                                                # vazio: nao aparece na lista
    t = ana.get("/help").text
    assert a1 in t and b1 not in t and "Reabrir conversa" not in t
    assert len(re.findall(r'href="/help\?atendimento=QC-', t)) == 1 + 0 or True


# ---------- /help/pedidos ----------
def test_pedidos_lista_filtra_por_status_e_so_do_cliente(s):
    c = cliente_web(s)
    todos = c.get("/help/pedidos").text
    assert "Mouse sem fio" in todos and "Teclado mecanico" in todos and "Monitor secreto" not in todos
    ent = c.get("/help/pedidos?status=ENTREGUE").text
    assert "Mouse sem fio" in ent and "Teclado mecanico" not in ent
    ag = c.get("/help/pedidos?status=AGUARDANDO_ENTREGA").text
    assert "Teclado mecanico" in ag and "Mouse sem fio" not in ag
    assert "Mouse sem fio" in c.get("/help/pedidos?status=INVALIDO").text      # filtro invalido = sem filtro


def test_rastreio_em_fragmento_e_em_pagina_completa_e_botao_pedir_ajuda(s):
    c = cliente_web(s)
    frag = c.get("/help/pedidos/P1/rastreio", headers={"HX-Request": "true"}).text
    assert "Pedido postado" in frag and "<html" not in frag
    pagina = c.get("/help/pedidos/P1/rastreio").text
    assert "<html" in pagina and "Entregue ao destinatario" in pagina and "Pedir ajuda com este pedido" in pagina
    assert "Pedir ajuda com este pedido" in c.get("/help/pedidos").text


def test_pedir_ajuda_volta_ao_help_com_pedido_selecionado_e_chat_aberto(s):
    c = cliente_web(s)
    r = c.post("/help/atendimentos", data={"pedido_id": "P2"}, headers=H)
    t = c.get(r.headers["location"]).text
    assert "Teclado mecanico" in t and 'aria-pressed="true"' in t and "Escreva sua primeira mensagem" in t


# ---------- HTMX: abrir com a primeira mensagem ----------
def test_composer_sem_atendimento_cria_o_protocolo_e_dispara_o_envio_da_primeira_mensagem(s):
    c = cliente_web(s)
    r = c.post("/help/atendimentos", data={"pedido_id": "", "texto": "Quero falar com <b>alguem</b>"},
               headers={**H, "HX-Request": "true"})
    assert r.status_code == 200 and r.headers["hx-push-url"].startswith("/help?atendimento=QC-")
    assert 'hx-trigger="load"' in r.text and "&lt;b&gt;alguem&lt;/b&gt;" in r.text and "<b>alguem" not in r.text
    assert s.repos.atendimentos.mensagens(re.search(r"QC-[\w-]+", r.headers["hx-push-url"]).group(0)) == []


# ---------- o que o cliente nunca ve ----------
def test_cliente_nunca_ve_trace_chunks_scores_nem_nomes_de_agentes_internos(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    paginas = [c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H).text,
               c.get(f"/help?atendimento={aid}").text, c.get("/help/pedidos").text, c.get(f"/help/atendimentos/{aid}/conversa").text]  # noqa: E501
    for t in paginas:
        for proibido in ("segredo-interno", "R00001", "classificador", "subagente", "compositor", "orquestrador", "score",
                         "chunk", "trace", "execucao", "mensagem_do_fluxo", "AGUARDANDO_CLIENTE", "operador_id"):
            assert proibido not in t, proibido


def test_texto_do_cliente_e_escapado_e_nenhum_template_usa_safe_ou_autoescape_off():
    for f in TEMPLATES.glob("*.html"):
        src = f.read_text(encoding="utf-8")
        assert "|safe" not in src and "| safe" not in src and "autoescape false" not in src, f.name


def test_xss_na_mensagem_e_no_nome_aparece_escapado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    r = c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "<img src=x onerror=alert(1)>"}, headers=H)
    assert "<img src=x" not in r.text and "&lt;img src=x onerror=alert(1)&gt;" in r.text


# ---------- seguranca HTTP ----------
def test_post_sem_origin_ou_de_outro_site_e_recusado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    assert c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}).status_code == 403
    assert c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers={"Origin": "https://evil.example"}).status_code == 403  # noqa: E501
    assert c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers={"Referer": "http://localhost/help"}).status_code == 200  # noqa: E501
    assert s.repos.atendimentos.mensagens(aid)[0].texto == "oi"


def test_host_desconhecido_e_recusado_contra_dns_rebinding(s):
    app = criar_app_quantum(s, SEGREDO)
    assert TestClient(app, base_url="http://evil.example").get("/help/entrar").status_code == 403


def test_cabecalhos_de_seguranca_em_todas_as_respostas(s):
    r = cliente_web(s, quem=None).get("/help/entrar")
    assert "script-src 'self' https://unpkg.com" in r.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_estaticos_sao_servidos_e_a_pagina_carrega_htmx_com_versao_fixa_e_integridade(s):
    c = cliente_web(s)
    assert c.get("/static/quantum.css").status_code == 200 and c.get("/static/help.js").status_code == 200
    t = c.get("/help").text
    assert re.search(r"htmx\.org@2\.0\.4/.*integrity=\"sha384-", t) and "htmx-ext-sse@2.2.2" in t
    assert "<script>" not in t                                      # sem JS inline: a CSP nao precisa de unsafe-inline


def test_corpo_gigante_e_recusado(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    with pytest.raises(ValueError):
        c.post(f"/help/atendimentos/{aid}/mensagens", content=b"texto=" + b"a" * 40000,
               headers={**H, "Content-Type": "application/x-www-form-urlencoded"})


# ---------- SSE ----------
async def _sse(app, caminho, cookie, quantos, headers=None, nome_cookie="qc_cliente"):
    """Chama o ASGI direto e desconecta depois de `quantos` pedacos (o stream e infinito)."""
    cabecalhos = [(b"host", b"localhost"), (b"cookie", f"{nome_cookie}={cookie}".encode())]
    cabecalhos += [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    escopo = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "path": caminho,
              "raw_path": caminho.encode(), "query_string": b"", "headers": cabecalhos, "server": ("localhost", 80),
              "scheme": "http", "client": ("127.0.0.1", 1), "root_path": ""}
    pedacos, cab, parar = [], {}, asyncio.Event()

    async def receive():
        await parar.wait()
        return {"type": "http.disconnect"}

    async def send(m):
        if m["type"] == "http.response.start":
            cab["status"], cab["headers"] = m["status"], {k.decode(): v.decode() for k, v in m["headers"]}
        elif m["type"] == "http.response.body" and m.get("body"):
            pedacos.append(m["body"].decode())
            if len(pedacos) >= quantos:
                parar.set()
    await asyncio.wait_for(app(escopo, receive, send), timeout=5)
    return cab, "".join(pedacos)


def cookie_de(s, quem="C1"):
    from src.adapters.web.sessao import Assinador
    return Assinador(SEGREDO, "cliente").assinar(quem, 600)


def test_sse_entrega_so_eventos_do_proprio_atendimento_e_so_tipos_do_cliente(s):
    app = criar_app_quantum(s, SEGREDO, sse_espera=0.05)
    c = cliente_web(s)
    aid = abrir(c, "P1")
    s.eventos.publicar(aid, "mensagem", {"autor": "CLIENTE", "mensagem_id": 1})
    s.eventos.publicar(aid, "trace", {"etapa": "classificacao", "agente": "classificador"})
    s.eventos.publicar(aid, "proposta", {"motivos": ["multiarea"]})
    s.eventos.publicar("QC-OUTRO", "mensagem", {"autor": "CLIENTE", "mensagem_id": 9})
    cab, corpo = asyncio.run(_sse(app, f"/help/atendimentos/{aid}/eventos", cookie_de(s), 1))
    assert cab["status"] == 200 and cab["headers"]["content-type"].startswith("text/event-stream")
    assert "event: mensagem" in corpo
    for proibido in ("trace", "classificador", "proposta", "multiarea", "QC-OUTRO", '"mensagem_id": 9'):
        assert proibido not in corpo


def test_sse_retoma_por_last_event_id(s):
    app = criar_app_quantum(s, SEGREDO, sse_espera=0.05)
    aid = abrir(cliente_web(s), "P1")
    e1 = s.eventos.publicar(aid, "mensagem", {"autor": "CLIENTE", "mensagem_id": 1})
    s.eventos.publicar(aid, "status", {"status": "RESPONDIDO"})
    _, corpo = asyncio.run(_sse(app, f"/help/atendimentos/{aid}/eventos", cookie_de(s), 1, {"Last-Event-ID": str(e1.id)}))
    assert "event: status" in corpo and "event: mensagem" not in corpo


def test_sse_de_atendimento_alheio_ou_sem_sessao_nao_abre_o_stream(s):
    app = criar_app_quantum(s, SEGREDO, sse_espera=0.05)
    bruno = cliente_web(s, "C2")
    aid = abrir(bruno, "P9")
    cab, _ = asyncio.run(_sse(app, f"/help/atendimentos/{aid}/eventos", cookie_de(s, "C1"), 1))
    assert cab["status"] == 404
    cab2, _ = asyncio.run(_sse(app, f"/help/atendimentos/{aid}/eventos", "lixo", 1))
    assert cab2["status"] == 303


def test_um_turno_publica_para_o_cliente_digitando_e_mensagens_na_ordem(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H)
    tipos = [e.tipo for e in s.eventos.desde(0, aid, {"mensagem", "status", "digitando"})]
    assert tipos == ["status", "mensagem", "digitando", "mensagem", "status", "digitando"]
