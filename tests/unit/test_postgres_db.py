"""Schema versionado, prontidao e seed no PostgreSQL (precisa de TEST_DATABASE_URL; senao, pulado)."""
import threading
from pathlib import Path

import pytest

from src.adapters.postgres_db import MIGRACOES, PostgresBanco, e_url_postgres
from src.bootstrap import semear
from src.domain.errors import ConfigurationError

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"


def _versoes(banco):
    with banco.conexao() as con:
        return [r["versao"] for r in con.execute("select versao from schema_versao order by versao")]


def test_migrar_e_idempotente_e_chega_na_ultima_versao(banco_pg):
    banco_pg.migrar()
    banco_pg.migrar()
    assert _versoes(banco_pg) == [v for v, _ in MIGRACOES]


def test_varias_tasks_migrando_ao_mesmo_tempo_nao_quebram(banco_pg):
    erros = []

    def migra():
        try:
            banco_pg.migrar()
        except Exception as e:  # noqa: BLE001 - o teste coleta qualquer falha
            erros.append(e)
    ts = [threading.Thread(target=migra) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert erros == [] and _versoes(banco_pg) == [v for v, _ in MIGRACOES]


def test_prontidao_so_com_schema_migrado(banco_pg):
    assert banco_pg.acessivel() is False and banco_pg.existe_schema() is False
    banco_pg.migrar()
    assert banco_pg.acessivel() is True


def test_prontidao_falsa_com_banco_inalcancavel():
    banco = PostgresBanco("postgresql://ninguem@127.0.0.1:1/nada?connect_timeout=1", timeout=2)
    try:
        assert banco.acessivel() is False
    finally:
        banco.fechar()


def test_url_postgres_reconhecida():
    assert e_url_postgres("postgresql://u@h/db") and e_url_postgres("postgres://u@h/db")
    assert not e_url_postgres("sqlite:///x.db") and not e_url_postgres("") and not e_url_postgres(None)


def test_seed_no_postgres_e_idempotente_e_preserva_atendimentos(banco_pg):
    from src.adapters.postgres_repositorios import criar_repositorios_postgres
    env = {"DATABASE_URL": banco_pg.url}
    assert "98 clientes, 298 pedidos" in semear(csv=CSV, env=env)
    r = criar_repositorios_postgres(banco_pg)
    cid = r.clientes.listar()[0].id
    pedido = r.pedidos.listar(cid)[0]
    rastreio = r.pedidos.rastreio(pedido.id, cid)
    a = r.atendimentos.criar(cid, pedido.id)
    semear(csv=CSV, env=env)                                    # a task de seed de cada deploy roda de novo
    assert r.atendimentos.obter(a.id) == a
    assert r.pedidos.rastreio(pedido.id, cid) == rastreio and len(r.clientes.listar()) == 98


def test_seed_com_recriar_no_postgres_apaga_atendimentos(banco_pg):
    from src.adapters.postgres_repositorios import criar_repositorios_postgres
    env = {"DATABASE_URL": banco_pg.url}
    semear(csv=CSV, env=env)
    r = criar_repositorios_postgres(banco_pg)
    r.atendimentos.criar(r.clientes.listar()[0].id, None)
    semear(csv=CSV, env=env, recriar=True)
    assert criar_repositorios_postgres(banco_pg).atendimentos.listar() == []


def test_recriar_e_recusado_em_prod_antes_de_tocar_no_banco():
    with pytest.raises(ConfigurationError, match="AMBIENTE=prod"):
        semear(csv=CSV, recriar=True, env={"AMBIENTE": "prod", "DATABASE_URL": "postgresql://u@127.0.0.1:1/x"})


def test_database_url_que_nao_e_postgres_e_erro_de_configuracao():
    with pytest.raises(ConfigurationError, match="postgresql://"):
        semear(csv=CSV, env={"DATABASE_URL": "mysql://u@h/db"})


def test_servico_completo_sobre_postgres_atende_e_o_operador_ve_o_trace(banco_pg, tmp_path):
    """Mesmo fluxo do teste de montar_quantum com SQLite, agora com DATABASE_URL: atendimento, trace e prontidao."""
    import re

    from fastapi.testclient import TestClient

    from src.adapters.postgres_repositorios import criar_repositorios_postgres
    from src.bootstrap import montar_quantum
    from tests.fakes.embedding import HashEmbedding
    from tests.unit.test_bootstrap_quantum import SEGREDO, H
    from tests.unit.test_bootstrap_servico import cfg, roteiro

    env = {"DATABASE_URL": banco_pg.url, "SESSAO_SEGREDO": SEGREDO, "OPERADOR_USUARIO": "maria",
           "OPERADOR_SENHA": "senha-forte-123"}
    semear(csv=CSV, env=env)
    c = TestClient(montar_quantum(env, roteiro(), HashEmbedding(), cfg(tmp_path)), base_url="http://localhost",
                   follow_redirects=False)
    assert c.get("/health/ready").status_code == 200
    repos = criar_repositorios_postgres(banco_pg)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)
    c.post("/help/entrar", data={"cliente_id": cliente.id}, headers=H)
    r = c.post("/help/atendimentos", data={"pedido_id": pedido.id, "atalho": "produto-com-defeito"}, headers=H)
    aid = re.search(r"QC-[\w-]+", r.headers["location"]).group(0)
    c.post(f"/help/atendimentos/{aid}/mensagens", data={"texto": "O produto chegou com defeito.",
                                                         "atalho": "produto-com-defeito"}, headers=H)
    assert [m.autor.value for m in repos.atendimentos.mensagens(aid)][:2] == ["CLIENTE", "ATENDIMENTO"]
    op = TestClient(c.app, base_url="http://localhost", follow_redirects=False)
    assert op.post("/operador/entrar", data={"usuario": "maria", "senha": "senha-forte-123"}, headers=H).status_code == 303
    assert "subagente:defeito" in op.get(f"/operador/atendimentos/{aid}").text
