"""Gravacao da seed no banco e comando `seed` (idempotente; --recriar apaga tudo e e recusado em prod)."""
from pathlib import Path

import pytest
from typer.testing import CliRunner

from src.adapters.cli import criar_app
from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.bootstrap import semear
from src.domain.errors import ConfigurationError

RAIZ = Path(__file__).resolve().parents[2]
CSV = RAIZ / "data" / "chamados-200.csv"


def test_semear_cria_banco_com_clientes_pedidos_e_rastreio(tmp_path):
    db = tmp_path / "q.db"
    resumo = semear(db, csv=CSV)
    r = criar_repositorios_sqlite(db)
    assert len(r.clientes.listar()) == 98 and "98 clientes" in resumo and "298 pedidos" in resumo
    cliente = r.clientes.listar()[0]
    pedidos = r.pedidos.listar(cliente.id)
    assert pedidos and r.pedidos.rastreio(pedidos[0].id, cliente.id)


def test_semear_de_novo_e_idempotente_e_preserva_atendimentos(tmp_path):
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    r = criar_repositorios_sqlite(db)
    cid = r.clientes.listar()[0].id
    pedido = r.pedidos.listar(cid)[0]
    rastreio = r.pedidos.rastreio(pedido.id, cid)
    a = r.atendimentos.criar(cid, pedido.id)
    assert "98 clientes, 298 pedidos" in semear(db, csv=CSV)
    r2 = criar_repositorios_sqlite(db)
    assert r2.atendimentos.obter(a.id) == a and r2.pedidos.rastreio(pedido.id, cid) == rastreio
    assert len(r2.clientes.listar()) == 98


def test_recriar_e_recusado_em_prod(tmp_path):
    with pytest.raises(ConfigurationError, match="AMBIENTE=prod"):
        semear(tmp_path / "q.db", csv=CSV, recriar=True, env={"AMBIENTE": "prod"})
    assert not (tmp_path / "q.db").exists()


def test_semear_com_recriar_apaga_o_estado_anterior_e_e_deterministico(tmp_path):
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    antes = [p.id for p in criar_repositorios_sqlite(db).pedidos.listar("C0097")]
    r = criar_repositorios_sqlite(db)
    r.atendimentos.criar("C0097", None)
    semear(db, csv=CSV, recriar=True)
    r2 = criar_repositorios_sqlite(db)
    assert r2.atendimentos.listar() == [] and [p.id for p in r2.pedidos.listar("C0097")] == antes


def test_comando_seed_chama_o_semeador_injetado_e_informa_o_resultado(tmp_path):
    chamadas = []
    app = criar_app(lambda: None, semear=lambda db, recriar: chamadas.append((db, recriar)) or "pronto")
    r = CliRunner().invoke(app, ["seed", "--db", str(tmp_path / "x.db"), "--recriar"])
    assert r.exit_code == 0 and "pronto" in r.output and chamadas == [(tmp_path / "x.db", True)]


def test_comando_seed_traduz_erro_de_configuracao_em_codigo_1():
    def falha(db, recriar):
        raise ConfigurationError("banco ja existe")
    r = CliRunner().invoke(criar_app(lambda: None, semear=falha), ["seed"])
    assert r.exit_code == 1 and "banco ja existe" in r.output
