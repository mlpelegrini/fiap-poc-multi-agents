"""`montar_quantum`: ambiente -> app completo (SQLite real, fluxo real, so LLM/embedding sao dubles), incluindo a credencial
do operador (vinda so do ambiente) e o diagrama gerado do trace REAL gravado no SQLite."""
import html
import re

import pytest
from fastapi.testclient import TestClient

from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.bootstrap import credenciais_do_operador, montar_quantum, semear
from src.domain.errors import ConfigurationError
from tests.fakes.embedding import HashEmbedding
from tests.unit.test_bootstrap_servico import cfg, roteiro
from tests.unit.test_seed_gravacao import CSV

H = {"Origin": "http://localhost"}
SEGREDO = "segredo-de-teste-123456"


def web(tmp_path, **env):
    db = tmp_path / "q.db"
    if not db.exists():
        semear(db, csv=CSV)
    app = montar_quantum({"DB_PATH": str(db), "SESSAO_SEGREDO": SEGREDO, **env}, roteiro(), HashEmbedding(), cfg(tmp_path))
    return TestClient(app, base_url="http://localhost", follow_redirects=False), db


# ---------- credencial ----------
def test_sem_variaveis_do_operador_nao_ha_credencial_padrao():
    assert credenciais_do_operador({}) is None
    assert credenciais_do_operador({"OPERADOR_USUARIO": "  ", "OPERADOR_SENHA": ""}) is None


def test_so_uma_das_duas_variaveis_e_erro_claro_sem_ecoar_a_senha():
    with pytest.raises(ConfigurationError) as e:
        credenciais_do_operador({"OPERADOR_SENHA": "senha-secreta-123"})
    assert "OPERADOR_USUARIO" in str(e.value) and "senha-secreta-123" not in str(e.value)
    with pytest.raises(ConfigurationError, match="OPERADOR_SENHA"):
        credenciais_do_operador({"OPERADOR_USUARIO": "maria"})


def test_senha_curta_e_recusada_sem_ecoar_o_valor():
    with pytest.raises(ConfigurationError) as e:
        credenciais_do_operador({"OPERADOR_USUARIO": "maria", "OPERADOR_SENHA": "curta"})
    assert "8" in str(e.value) and "curta" not in str(e.value)


def test_credencial_nunca_aparece_no_repr():
    c = credenciais_do_operador({"OPERADOR_USUARIO": "maria", "OPERADOR_SENHA": "senha-secreta-123"})
    assert "senha-secreta-123" not in repr(c) and "maria" in repr(c)


# ---------- aplicacao montada ----------
def test_app_sem_credencial_sobe_com_o_help_e_o_operador_indisponivel(tmp_path, capsys):
    c, _ = web(tmp_path)
    assert c.get("/help/entrar").status_code == 200
    r = c.get("/operador/entrar")
    assert r.status_code == 503 and "OPERADOR_USUARIO" in r.text
    assert "OPERADOR_USUARIO" in capsys.readouterr().out


def test_operador_ve_o_diagrama_gerado_do_trace_real_gravado_no_sqlite(tmp_path):
    c, db = web(tmp_path, OPERADOR_USUARIO="maria", OPERADOR_SENHA="senha-forte-123")
    repos = criar_repositorios_sqlite(db)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)

    # o cliente conversa (fluxo completo da fase 1 com o roteiro de LLM)
    c.post("/help/entrar", data={"cliente_id": cliente.id}, headers=H)
    r = c.post("/help/atendimentos", data={"pedido_id": pedido.id, "atalho": "produto-com-defeito"}, headers=H)
    aid = re.search(r"QC-[\w-]+", r.headers["location"]).group(0)
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "O produto chegou com defeito.", "atalho": "produto-com-defeito"}, headers=H)  # noqa: E501

    # o operador entra por outra sessao e ve o mesmo atendimento
    op = TestClient(c.app, base_url="http://localhost", follow_redirects=False)
    assert op.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H).status_code == 303
    fila = op.get("/operador?area=defeito").text
    assert aid in fila and cliente.nome in fila
    pagina = op.get(f"/operador/atendimentos/{aid}").text
    fonte = html.unescape(re.search(r'<pre class="mermaid">(.*?)</pre>', pagina, re.S).group(1))
    for esperado in ("Cliente->>Atend: mensagem (atalho: Produto com defeito)", "Orq->>Clas:", "áreas: defeito",
                     "Orq->>SA_defeito:", "Orq->>Comp:", "Atend-->>Cliente: resposta entregue"):
        assert esperado in fonte, esperado
    # dados internos que so o operador ve
    assert "subagente:defeito" in pagina and pedido.origem_chamado_id in pagina
    # e o cliente continua sem ver nada disso
    assert pedido.origem_chamado_id not in c.get(f"/help?atendimento={aid}").text


def test_credencial_trocada_invalida_as_sessoes_antigas(tmp_path):
    c, _ = web(tmp_path, OPERADOR_USUARIO="maria", OPERADOR_SENHA="senha-forte-123")
    c.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
    assert c.get("/operador").status_code == 200
    c2, _ = web(tmp_path, OPERADOR_USUARIO="joao", OPERADOR_SENHA="senha-forte-123")
    c2.cookies.update(c.cookies)                           # mesmo segredo de sessao, outro usuario configurado
    assert c2.get("/operador").status_code == 303


def test_banco_ausente_e_erro_claro(tmp_path):
    with pytest.raises(ConfigurationError, match="seed"):
        montar_quantum({"DB_PATH": str(tmp_path / "nao-existe.db")}, roteiro(), HashEmbedding(), cfg(tmp_path))


# ---------- HITL de ponta a ponta (SQLite real + fluxo real da fase 1) ----------
def _atendimento_pausado_no_banco(c, db):
    """Cliente abre um atendimento pelo /help; o teste o leva ao estado de pausa com proposta retida no SQLite real."""
    from src.domain.atendimento import Autor, Mensagem, Proposta
    from src.domain.atendimento import StatusAtendimento as SA
    repos = criar_repositorios_sqlite(db)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)
    c.post("/help/entrar", data={"cliente_id": cliente.id}, headers=H)
    r = c.post("/help/atendimentos", data={"pedido_id": pedido.id}, headers=H)
    aid = re.search(r"QC-[\w-]+", r.headers["location"]).group(0)
    repos.atendimentos.adicionar_mensagem(Mensagem(atendimento_id=aid, autor=Autor.CLIENTE, texto="Chegou com defeito"))
    a = repos.atendimentos.obter(aid)
    for s in (SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR):
        n = a.transitar(s)
        repos.atendimentos.salvar(n, a.versao)
        a = n
    resposta = {"status": "AGUARDANDO_CLIENTE", "desfecho": "INSTRUCOES", "mensagem": "Envie uma foto do defeito.",
                "proximos_passos": ["Envie uma foto"], "avisos": ["Sem politica oficial na base"], "fontes": []}
    repos.atendimentos.salvar_proposta(Proposta(atendimento_id=aid, execucao="t1", conteudo={
        "resposta": resposta, "status": "AGUARDANDO_CLIENTE", "areas": ["defeito"], "motivos": ["baixa_confianca"]}))
    return aid, repos, cliente, pedido


def test_operador_aprova_no_sqlite_real_e_tudo_fica_registrado(tmp_path):
    c, db = web(tmp_path, OPERADOR_USUARIO="maria", OPERADOR_SENHA="senha-forte-123")
    aid, repos, cliente, _ = _atendimento_pausado_no_banco(c, db)
    op = TestClient(c.app, base_url="http://localhost", follow_redirects=False)
    op.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
    r = op.post(f"/operador/atendimentos/{aid}/acoes/aprovar", data={"justificativa": "Coerente"},
                headers={**H, "HX-Request": "true"})
    assert r.status_code == 200
    assert repos.atendimentos.obter(aid).status.value == "RESPONDIDO" and repos.atendimentos.proposta_pendente(aid) is None
    assert repos.atendimentos.mensagens(aid)[-1].texto == "Envie uma foto do defeito."
    (acao,) = repos.atendimentos.acoes(aid)
    assert (acao.tipo.value, acao.operador, acao.justificativa) == ("APROVAR", "maria", "Coerente")
    from src.adapters.sqlite_trace import SqliteTrace
    ev = [e for e in SqliteTrace(db).read(aid) if e.etapa == "acao_operador"]
    assert len(ev) == 1 and ev[0].agente == "operador:maria" and ev[0].decisao["justificativa"] == "Coerente"
    visto = c.get(f"/help/atendimentos/{aid}/conversa").text
    assert "Envie uma foto do defeito." in visto and "Sem politica oficial na base" in visto


def test_rejeitar_com_fluxo_real_leva_a_orientacao_ao_llm_como_dado_e_retem_o_resultado(tmp_path):
    from src.domain.atendimento import EstadoProposta
    from src.ports.llm import LLMResponse
    from tests.fakes.llm import ScriptedLLM, responde_cliente, tool_call
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    llm = ScriptedLLM(
        LLMResponse(tool_calls=[tool_call("defeito", confianca=0.9, justificativa="j")]),
        LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="Faltam dados.", status_sugerido="AGUARDANDO_CLIENTE",
                                          fontes_citadas=[], acoes_cliente=["Envie uma foto"], dados_faltantes=[])]),
        responde_cliente(mensagem="Reanalisado com a orientacao.", proximos_passos=["Envie uma foto"]))
    app = montar_quantum({"DB_PATH": str(db), "SESSAO_SEGREDO": SEGREDO, "OPERADOR_USUARIO": "maria",
                          "OPERADOR_SENHA": "senha-forte-123"}, llm, HashEmbedding(), cfg(tmp_path))
    c = TestClient(app, base_url="http://localhost", follow_redirects=False)
    aid, repos, _, _ = _atendimento_pausado_no_banco(c, db)
    op = TestClient(app, base_url="http://localhost", follow_redirects=False)
    op.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H)
    r = op.post(f"/operador/atendimentos/{aid}/acoes/rejeitar", headers={**H, "HX-Request": "true"},
                data={"justificativa": "Faltou contexto", "orientacao": "ORIENTACAO-DO-OPERADOR: produto entregue ha 40 dias"})
    assert r.status_code == 200
    prompts = " ".join(x["user"] for x in llm.calls)
    assert "ORIENTACAO-DO-OPERADOR" in prompts and "orientacao_operador" in prompts          # como dado de apoio do contexto
    import sqlite3
    estados = [x[0] for x in sqlite3.connect(db).execute("select estado from propostas where atendimento_id=? order by id", (aid,))]  # noqa: E501
    assert estados == [EstadoProposta.REJEITADA.value, EstadoProposta.PENDENTE.value]
    nova = repos.atendimentos.proposta_pendente(aid)
    assert nova.conteudo["resposta"]["mensagem"] == "Reanalisado com a orientacao." and nova.conteudo["reanalise"] is True
    assert repos.atendimentos.obter(aid).status.value == "AGUARDANDO_OPERADOR"
    assert "Reanalisado" not in c.get(f"/help/atendimentos/{aid}/conversa").text          # nada foi ao cliente


# ---------- API do contrato atender() ----------
def test_api_atender_usa_o_fluxo_real_e_informa_as_versoes_ativas(tmp_path):
    c, _ = web(tmp_path, API_ATENDER_TOKEN="k" * 32)
    r = c.post("/api/atender", json={"texto": "Meu pedido atrasou e o rastreio parou"},
               headers={"Authorization": "Bearer " + "k" * 32})
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["status"] and corpo["resposta"] and corpo["chamado_id"].startswith("API-")
    assert set(corpo["versoes"]) >= {"provedor", "modelo", "embeddings"}


def test_sem_token_a_api_fica_indisponivel(tmp_path):
    c, _ = web(tmp_path)
    assert c.post("/api/atender", json={"texto": "oi"}, headers={"Authorization": "Bearer x"}).status_code == 503


def test_token_curto_e_recusado_sem_ecoar_o_valor(tmp_path):
    curto = "c" * 16                               # gerado: literal parecido com chave dispara o gitleaks
    with pytest.raises(ConfigurationError, match="API_ATENDER_TOKEN") as e:
        web(tmp_path, API_ATENDER_TOKEN=curto)
    assert curto not in str(e.value)
