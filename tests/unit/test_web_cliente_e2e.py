"""Web do cliente ponta a ponta sem rede: seed -> SQLite real -> servico real (Agente de Atendimento + fluxo da fase 1)
-> rotas HTTP. So o LLM e os embeddings sao dubles de tests/."""
import re

from fastapi.testclient import TestClient

from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.adapters.web.quantum import criar_app_quantum
from src.bootstrap import montar_servico, semear
from tests.fakes.embedding import HashEmbedding
from tests.unit.test_bootstrap_servico import cfg, roteiro
from tests.unit.test_seed_gravacao import CSV

H = {"Origin": "http://localhost"}


def test_cliente_conversa_pelo_navegador_e_recebe_o_desfecho_do_fluxo_completo(tmp_path):
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    repos = criar_repositorios_sqlite(db)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)
    s = montar_servico(cfg(tmp_path), roteiro(), HashEmbedding(), db)
    web = TestClient(criar_app_quantum(s, "segredo-de-teste-123456"), base_url="http://localhost", follow_redirects=False)

    assert web.post("/help/entrar", data={"cliente_id": cliente.id}, headers=H).status_code == 303
    r = web.post("/help/atendimentos", data={"pedido_id": pedido.id, "atalho": "produto-com-defeito"}, headers=H)
    aid = re.search(r"QC-[\w-]+", r.headers["location"]).group(0)
    assert pedido.produto in web.get(r.headers["location"]).text

    r = web.post(f"/help/atendimentos/{aid}/mensagens", headers=H,
                 data={"texto": "O produto chegou com defeito e nao funciona.", "atalho": "produto-com-defeito"})
    assert r.status_code == 200
    for esperado in ("Entendi.", "Precisamos de uma foto.", "Aguardo a foto.", "O que precisamos de você",
                     "Envie uma foto do defeito"):
        assert esperado in r.text
    for proibido in ("subagente", "classificador", "compositor", "score", "trace", "chunk", "execucao"):
        assert proibido not in r.text

    # o operador (M7) tera tudo no trace persistido; o cliente nada
    etapas = {e.etapa for e in s.trace.read(aid)}
    assert {"atendimento_aberto", "mensagem_cliente", "classificacao", "subagente", "composicao", "turno_concluido"} <= etapas
    (ev,) = [e for e in s.trace.read(aid) if e.etapa == "mensagem_cliente"]
    assert ev.entrada_projetada["atalho"] == "Produto com defeito"
    assert "Entendi." in web.get(f"/help?atendimento={aid}").text


def test_dois_clientes_em_paralelo_nao_veem_nada_um_do_outro(tmp_path):
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    repos = criar_repositorios_sqlite(db)
    c1, c2 = repos.clientes.listar()[:2]
    s = montar_servico(cfg(tmp_path), roteiro(), HashEmbedding(), db)
    app = criar_app_quantum(s, "segredo-de-teste-123456")
    w1 = TestClient(app, base_url="http://localhost", follow_redirects=False)
    w2 = TestClient(app, base_url="http://localhost", follow_redirects=False)
    w1.post("/help/entrar", data={"cliente_id": c1.id}, headers=H)
    w2.post("/help/entrar", data={"cliente_id": c2.id}, headers=H)
    aid = re.search(r"QC-[\w-]+", w1.post("/help/atendimentos", data={"pedido_id": ""}, headers=H).headers["location"]).group(0)
    assert w2.get(f"/help?atendimento={aid}").status_code == 404
    produto_de_c1 = repos.pedidos.listar(c1.id)[0].produto
    exclusivo = produto_de_c1 not in {p.produto for p in repos.pedidos.listar(c2.id)}
    assert not exclusivo or produto_de_c1 not in w2.get("/help/pedidos").text
