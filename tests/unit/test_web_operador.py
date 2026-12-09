"""Painel do operador (/operador): credencial propria, isolamento em relacao ao /help, fila ao vivo, detalhe com trace
completo e diagrama Mermaid gerado do trace. Sem rede: so o LLM/fluxo sao dubles de tests/."""
import asyncio
import re

import pytest
from fastapi.testclient import TestClient

from src.adapters.web.credencial_operador import CredenciaisOperador
from src.adapters.web.quantum import criar_app_quantum
from src.adapters.web.sessao import Assinador
from src.application.agente_atendimento import ResultadoTurno
from src.domain.atendimento import AcaoOperador, Autor, Cliente, Mensagem, TipoAcao
from src.ports.trace import ChunkTrace, TraceEvent
from tests.fakes.servico import servico_fake
from tests.unit.test_enviar_mensagem import AgenteFake
from tests.unit.test_web_cliente import SEGREDO, H, _sse, abrir, cliente_web, resposta_com_desfecho

CRED = CredenciaisOperador("maria", "senha-forte-123")
TEMPLATES_DIR = __import__("pathlib").Path(__file__).resolve().parents[2] / "src" / "adapters" / "web" / "templates"


@pytest.fixture
def s():
    return servico_fake(resposta_com_desfecho())


def app_de(s, cred=CRED, **kw):
    return criar_app_quantum(s, SEGREDO, sse_espera=0.05, operador=cred, **kw)


def operador_web(s, logado=True, **kw):
    c = TestClient(app_de(s, **kw), base_url="http://localhost", follow_redirects=False)
    if logado:
        r = c.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
        assert r.status_code == 303, r.text
    return c


def cookie_operador(usuario="maria", segredo=SEGREDO, finalidade="operador"):
    return Assinador(segredo, finalidade).assinar(usuario, 600)


def conversa_pausada(s, texto="Meu mouse nao liga; e a minha senha e <b>1234</b>"):
    """Cliente real conversa pelo /help; o turno pausa com proposta retida e trace de verdade."""
    original = s.enviar._agente
    s.enviar._agente = AgenteFake(ResultadoTurno(
        proposta={"resposta": {"mensagem": "RASCUNHO-DO-FLUXO", "desfecho": "INSTRUCOES", "proximos_passos": ["Enviar foto"],
                               "avisos": ["Aviso honesto"]}, "motivos": ["multiarea", "baixa_confianca"], "areas": ["defeito", "entrega"]},  # noqa: E501
        motivos_pausa=["multiarea", "baixa_confianca"]))
    c = cliente_web(s)
    aid = abrir(c, "P1")
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": texto}, headers=H)
    s.enviar._agente = original                 # os demais clientes do teste voltam ao agente normal
    return aid


def trace_de_fluxo(s, aid, erro="<img src=x onerror=alert(1)>"):
    s.trace.record(TraceEvent(execucao="t9", ticket_id=aid, agente="classificador", etapa="classificacao",
                              decisao={"areas": ["defeito"], "sem_rota": False}))
    s.trace.record(TraceEvent(
        execucao="t9", ticket_id=aid, agente="subagente:defeito", etapa="subagente", status="AGUARDANDO_CLIENTE",
        chunks=[ChunkTrace(id="R00042", score=0.8123, texto="TRECHO-INTERNO-DA-BASE", linha_csv=42, classe="divergente_defeito",
                           usado=True)], erros=[erro], decisao={"conclusao": "CONCLUSAO-DO-AGENTE"}))


# ---------- configuracao e autenticacao ----------
def test_sem_credencial_configurada_o_painel_fica_indisponivel_com_mensagem_clara_e_o_help_segue(s):
    c = TestClient(app_de(s, cred=None), base_url="http://localhost", follow_redirects=False)
    for url in ("/operador", "/operador/entrar", "/operador/fila", "/operador/atendimentos/X"):
        r = c.get(url)
        assert r.status_code == 503 and "OPERADOR_USUARIO" in r.text and "OPERADOR_SENHA" in r.text
    assert c.get("/help/entrar").status_code == 200


def test_credencial_exige_usuario_e_senha_nao_triviais():
    with pytest.raises(ValueError):
        CredenciaisOperador("", "senha-forte-123")
    with pytest.raises(ValueError):
        CredenciaisOperador("maria", "curta")


def test_sem_sessao_tudo_redireciona_para_a_entrada_do_operador(s):
    c = operador_web(s, logado=False)
    for url in ("/operador", "/operador/fila", "/operador/atendimentos/QC-1", "/operador/atendimentos/QC-1/painel"):
        r = c.get(url)
        assert r.status_code == 303 and r.headers["location"] == "/operador/entrar", url


def test_entrar_define_cookie_assinado_httponly_samesite_strict_restrito_ao_operador(s):
    c = operador_web(s, logado=False)
    r = c.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
    assert r.status_code == 303 and r.headers["location"] == "/operador"
    cab = r.headers["set-cookie"].lower()
    assert cab.startswith("qc_operador=") and "httponly" in cab and "samesite=strict" in cab and "path=/operador" in cab
    assert "senha-forte-123" not in r.headers["set-cookie"]
    assert c.get("/operador").status_code == 200


def test_usuario_ou_senha_errados_dao_a_mesma_mensagem_e_nenhum_cookie(s):
    c = operador_web(s, logado=False)
    a = c.post("/operador/entrar", data={"usuario": "maria", "senha": "errada-errada"}, headers=H)
    b = c.post("/operador/entrar", data={"usuario": "outro", "senha": "senha-forte-123"}, headers=H)
    for r in (a, b):
        assert r.status_code == 401 and "Usuário ou senha inválidos" in r.text and "set-cookie" not in r.headers
    assert re.sub(r"\s+", " ", a.text) == re.sub(r"\s+", " ", b.text)


def test_tentativas_seguidas_erradas_bloqueiam_ate_a_senha_certa(s):
    c = operador_web(s, logado=False)
    for _ in range(5):
        assert c.post("/operador/entrar", data={"usuario": "maria", "senha": "errada-errada"}, headers=H).status_code == 401
    r = c.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
    assert r.status_code == 429 and "set-cookie" not in r.headers


def test_cookie_de_cliente_nao_vale_no_operador_e_o_do_operador_nao_vale_no_help(s):
    c = operador_web(s, logado=False)
    c.headers["cookie"] = f"qc_operador={Assinador(SEGREDO, 'cliente').assinar('maria', 600)}"
    assert c.get("/operador").status_code == 303                       # assinado com a finalidade "cliente"
    c.headers["cookie"] = f"qc_operador={cookie_operador(segredo='outro-segredo-qualquer-123')}"
    assert c.get("/operador").status_code == 303                       # outro segredo
    c.headers["cookie"] = f"qc_cliente={cookie_operador('C1')}"
    assert c.get("/help").status_code == 303                           # cookie de operador nao autentica cliente
    c.headers["cookie"] = f"qc_operador={cookie_operador()}"
    assert c.get("/operador").status_code == 200


def test_cliente_logado_no_help_nao_acessa_o_operador(s):
    app = app_de(s)
    c = TestClient(app, base_url="http://localhost", follow_redirects=False)
    c.post("/help/entrar", data={"cliente_id": "C1"}, headers=H)
    assert c.get("/help").status_code == 200
    r = c.get("/operador")
    assert r.status_code == 303 and r.headers["location"] == "/operador/entrar"


def test_sair_encerra_a_sessao_do_operador(s):
    c = operador_web(s)
    r = c.post("/operador/sair", headers=H)
    assert r.status_code == 303 and "qc_operador=" in r.headers["set-cookie"] and "max-age=0" in r.headers["set-cookie"].lower()
    c.cookies.clear()
    assert c.get("/operador").status_code == 303


def test_post_do_operador_sem_origin_e_recusado(s):
    c = operador_web(s, logado=False)
    assert c.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}).status_code == 403


# ---------- fila ----------
def test_fila_lista_atendimentos_de_todos_os_clientes_com_pendentes_primeiro(s):
    aid1 = conversa_pausada(s)
    c2 = cliente_web(s, "C2")
    aid2 = abrir(c2, "P9")
    c2.post(f"/help/atendimentos/{aid2}/mensagens", data={"texto": "oi"}, headers=H)
    t = operador_web(s).get("/operador").text
    assert aid1 in t and aid2 in t and "Ana" in t and "Bruno" in t
    assert t.index(aid1) < t.index(aid2)                                # pausado (aguardando operador) antes
    assert f"/operador/atendimentos/{aid1}" in t


def test_fila_tem_filtros_e_ignora_valor_invalido(s):
    aid = conversa_pausada(s)
    c2 = cliente_web(s, "C2")
    aid2 = abrir(c2, "P9")
    c2.post(f"/help/atendimentos/{aid2}/mensagens", data={"texto": "oi"}, headers=H)
    op = operador_web(s)
    por = lambda q: op.get("/operador/fila" + q).text  # noqa: E731
    assert aid in por("?status=AGUARDANDO_OPERADOR") and aid2 not in por("?status=AGUARDANDO_OPERADOR")
    assert aid2 in por("?busca=bruno") and aid not in por("?busca=bruno")
    assert aid in por("?pendentes=1") and aid2 not in por("?pendentes=1")
    assert aid in por("?status=INVENTADO") and aid2 in por("?status=INVENTADO")          # filtro invalido e ignorado
    trace_de_fluxo(s, aid)
    assert aid in por("?area=defeito") and aid2 not in por("?area=defeito")
    assert "nenhum atendimento" in por("?busca=zzzz").lower()


def test_fila_escapa_texto_hostil(s):
    conversa_pausada(s)
    s.repos.clientes.salvar(Cliente(id="C1", nome="<script>alert(1)</script>"))
    t = operador_web(s).get("/operador").text
    assert "<script>alert(1)</script>" not in t and "&lt;script&gt;alert(1)&lt;/script&gt;" in t


def test_fila_vazia_diz_que_nao_ha_atendimentos(s):
    assert "nenhum atendimento" in operador_web(s).get("/operador").text.lower()


# ---------- detalhe ----------
def test_detalhe_mostra_conversa_proposta_retida_motivos_e_dados_internos(s):
    aid = conversa_pausada(s)
    trace_de_fluxo(s, aid)
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    assert aid in t and "Ana" in t and "Mouse sem fio" in t
    assert "Meu mouse nao liga" in t
    for esperado in ("RASCUNHO-DO-FLUXO", "multiarea", "baixa_confianca", "Enviar foto", "Aviso honesto",
                     "subagente:defeito", "R00042", "0,81", "TRECHO-INTERNO-DA-BASE", "CONCLUSAO-DO-AGENTE",
                     "AGUARDANDO_OPERADOR"):
        assert esperado in t, esperado


def test_detalhe_escapa_texto_hostil_em_toda_parte(s):
    aid = conversa_pausada(s, "<script>alert('xss')</script>")
    trace_de_fluxo(s, aid)
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    for perigoso in ("<script>alert('xss')</script>", "<img src=x onerror=alert(1)>"):
        assert perigoso not in t
    assert "&lt;img src=x onerror=alert(1)&gt;" in t


def test_detalhe_traz_diagrama_mermaid_gerado_do_trace_real(s):
    aid = conversa_pausada(s)
    trace_de_fluxo(s, aid)
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    m = re.search(r'<pre class="mermaid">(.*?)</pre>', t, re.S)
    assert m, "o diagrama precisa estar numa tag pre.mermaid"
    fonte = __import__("html").unescape(m.group(1))
    assert fonte.lstrip().startswith("sequenceDiagram")
    for esperado in ("Cliente->>Atend: mensagem", "Orq->>Clas:", "Orq->>SA_defeito:", "Atend-)Op: caso pausado: multiarea, baixa_confianca"):  # noqa: E501
        assert esperado in fonte, esperado
    assert "mermaid@11.4.1" in t and re.search(r'mermaid@11\.4\.1/dist/mermaid\.min\.js"[^>]*integrity="sha384-', t)
    assert "<details" in t and "sequenceDiagram" in t.split("<details", 1)[1]        # fonte do diagrama como texto (fallback)


def test_diagrama_nao_inventa_etapas_sem_trace(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    fonte = __import__("html").unescape(re.search(r'<pre class="mermaid">(.*?)</pre>',
                                                  operador_web(s).get(f"/operador/atendimentos/{aid}").text, re.S).group(1))
    assert "Clas" not in fonte and "SA_" not in fonte and "Comp" not in fonte


def test_detalhe_mostra_o_registro_de_acoes_do_operador(s):
    aid = conversa_pausada(s)
    s.repos.atendimentos.registrar_acao(AcaoOperador(atendimento_id=aid, operador="maria", tipo=TipoAcao.ASSUMIR,
                                                     justificativa="vou ligar para o cliente"))
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    assert "ASSUMIR" in t and "maria" in t and "vou ligar para o cliente" in t


def test_detalhe_so_mostra_proposta_quando_existe_uma_pendente(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    assert "RASCUNHO" not in t and "Nenhuma proposta pendente" in t


def test_detalhe_inexistente_e_404(s):
    r = operador_web(s).get("/operador/atendimentos/QC-NAO-EXISTE")
    assert r.status_code == 404


def test_painel_em_fragmento_acompanha_o_que_o_cliente_faz_em_paralelo(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    op = operador_web(s)
    antes = op.get(f"/operador/atendimentos/{aid}/painel")
    assert antes.status_code == 200 and "<html" not in antes.text and "Primeira dúvida" not in antes.text
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "Primeira dúvida"}, headers=H)
    depois = op.get(f"/operador/atendimentos/{aid}/painel").text
    assert "Primeira dúvida" in depois and "Vamos resolver isso." in depois and "Cliente->>Atend: mensagem" in __import__("html").unescape(depois)  # noqa: E501


def test_mensagens_do_operador_e_da_resposta_do_fluxo_sao_identificadas(s):
    c = cliente_web(s)
    aid = abrir(c, "P1")
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "oi"}, headers=H)
    s.repos.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=aid, autor=Autor.OPERADOR, texto="Aqui e a Maria."))
    t = operador_web(s).get(f"/operador/atendimentos/{aid}").text
    assert "Cliente" in t and "Atendimento virtual" in t and "Operador" in t and "Aqui e a Maria." in t


# ---------- seguranca / apresentacao ----------
def test_csp_do_operador_libera_so_o_mermaid_fixado_e_a_do_cliente_nao(s):
    op = operador_web(s)
    cspo = op.get("/operador").headers["content-security-policy"]
    assert "https://cdn.jsdelivr.net" in cspo and "script-src 'self' https://unpkg.com https://cdn.jsdelivr.net" in cspo
    assert "'unsafe-eval'" not in cspo and "script-src 'unsafe-inline'" not in cspo
    cli = cliente_web(s).get("/help").headers["content-security-policy"]
    assert "jsdelivr" not in cli and "style-src 'self';" in cli and "unsafe-inline" not in cli


def test_paginas_do_operador_nao_sao_cacheaveis_e_nao_ha_js_inline(s):
    aid = conversa_pausada(s)
    op = operador_web(s)
    for url in ("/operador", f"/operador/atendimentos/{aid}", "/operador/entrar"):
        r = op.get(url)
        assert r.headers["cache-control"] == "no-store"
        assert "<script>" not in r.text and not re.search(r"\son[a-z]+=", r.text), url


def test_templates_do_operador_nao_usam_safe_nem_desligam_autoescape():
    for f in TEMPLATES_DIR.glob("*.html"):
        t = f.read_text(encoding="utf-8")
        assert "|safe" not in t and "autoescape false" not in t, f.name


def test_a_pagina_da_fila_nao_carrega_o_mermaid(s):
    assert "mermaid" not in operador_web(s).get("/operador").text.lower().replace("pre class", "")


# ---------- aviso de "precisa de um operador" ----------
def test_pendentes_lista_so_quem_precisa_de_um_humano_e_exige_sessao(s):
    pausado = conversa_pausada(s)
    c2 = cliente_web(s, "C2")
    normal = abrir(c2, "P9")
    c2.post(f"/help/atendimentos/{normal}/mensagens", data={"texto": "oi"}, headers=H)          # respondido pelo agente
    op = operador_web(s)
    r = op.get("/operador/pendentes")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json") and r.headers["cache-control"] == "no-store"  # noqa: E501
    dados = r.json()
    assert dados["total"] == 1 and [i["id"] for i in dados["itens"]] == [pausado]
    assert set(dados["itens"][0]) == {"id", "cliente", "pedido"}                                  # so o minimo, sem HTML
    sem_sessao = operador_web(s, logado=False).get("/operador/pendentes")
    assert sem_sessao.status_code == 303 and sem_sessao.headers["location"] == "/operador/entrar"


def test_pendentes_fica_vazio_quando_nada_espera_o_operador(s):
    assert operador_web(s).get("/operador/pendentes").json() == {"total": 0, "itens": []}


def test_aviso_do_operador_so_existe_nas_paginas_com_sessao(s):
    assert 'id="alerta-operador"' in operador_web(s).get("/operador").text
    assert 'id="alerta-operador"' not in operador_web(s, logado=False).get("/operador/entrar").text


def test_estatico_do_operador_e_servido(s):
    op = operador_web(s, logado=False)
    assert op.get("/static/operador.js").status_code == 200 and op.get("/static/operador.css").status_code == 200


# ---------- tempo real ----------
def test_sse_do_operador_entrega_todos_os_tipos_de_todos_os_atendimentos(s):
    app = app_de(s)
    s.eventos.publicar("QC-A", "mensagem", {"autor": "CLIENTE"})
    s.eventos.publicar("QC-B", "trace", {"etapa": "classificacao", "agente": "classificador"})
    s.eventos.publicar("QC-B", "proposta", {"motivos": ["multiarea"]})
    cab, corpo = asyncio.run(_sse_operador(app, "/operador/eventos", cookie_operador(), 3))
    assert cab["status"] == 200 and cab["headers"]["content-type"].startswith("text/event-stream")
    for esperado in ("event: mensagem", "event: trace", "event: proposta"):      # vindos de QC-A e de QC-B
        assert esperado in corpo, esperado
    assert corpo.count("event:") == 3


def test_sse_do_operador_por_atendimento_filtra_e_retoma(s):
    app = app_de(s)
    aid = conversa_pausada(s)                    # eventos reais deste atendimento (status, mensagem, proposta...)
    s.eventos.publicar("QC-OUTRO", "proposta", {"motivos": ["do-outro"]})
    meus = s.eventos.desde(0, aid)
    cab, corpo = asyncio.run(_sse_operador(app, f"/operador/atendimentos/{aid}/eventos", cookie_operador(), len(meus)))
    assert cab["status"] == 200 and "event: proposta" in corpo and "do-outro" not in corpo
    assert [int(x) for x in re.findall(r"(?m)^id: (\d+)$", corpo)] == [e.id for e in meus]
    _, retomado = asyncio.run(_sse_operador(app, f"/operador/atendimentos/{aid}/eventos", cookie_operador(), 1,
                                            {"Last-Event-ID": str(meus[-2].id)}))
    assert [int(x) for x in re.findall(r"(?m)^id: (\d+)$", retomado)] == [meus[-1].id]



def test_sse_do_operador_exige_a_sessao_do_operador(s):
    app = app_de(s)
    cab, _ = asyncio.run(_sse_operador(app, "/operador/eventos", "lixo", 1))
    assert cab["status"] == 303
    cab2, _ = asyncio.run(_sse_operador(app, "/operador/eventos", Assinador(SEGREDO, "cliente").assinar("C1", 600), 1))
    assert cab2["status"] == 303


async def _sse_operador(app, caminho, cookie, quantos, headers=None):
    return await _sse(app, caminho, cookie, quantos, headers, nome_cookie="qc_operador")


# ---------- operador e cliente ao mesmo tempo ----------
def test_cliente_nao_ve_nada_do_que_o_operador_ve_mesmo_no_mesmo_atendimento(s):
    aid = conversa_pausada(s)
    trace_de_fluxo(s, aid)
    s.repos.atendimentos.registrar_acao(AcaoOperador(atendimento_id=aid, operador="maria", tipo=TipoAcao.ASSUMIR,
                                                     justificativa="JUSTIFICATIVA-INTERNA"))
    cli = TestClient(app_de(s), base_url="http://localhost", follow_redirects=False)
    cli.post("/help/entrar", data={"cliente_id": "C1"}, headers=H)
    t = cli.get(f"/help?atendimento={aid}").text + cli.get(f"/help/atendimentos/{aid}/conversa").text
    for proibido in ("RASCUNHO-DO-FLUXO", "multiarea", "R00042", "TRECHO-INTERNO", "JUSTIFICATIVA-INTERNA", "mermaid",
                     "subagente", "sequenceDiagram"):
        assert proibido not in t, proibido
    r = cli.get(f"/operador/atendimentos/{aid}")                     # a sessao do cliente nao abre o painel
    assert r.status_code == 303 and r.headers["location"] == "/operador/entrar"
