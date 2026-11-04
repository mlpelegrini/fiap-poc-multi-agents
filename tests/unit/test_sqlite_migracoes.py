"""Schema versionado em codigo (so o adaptador SQLite)."""
import sqlite3

import pytest

from src.adapters.sqlite_db import MIGRACOES, abrir, migrar


def test_banco_novo_e_migrado_para_a_ultima_versao(tmp_path):
    caminho = tmp_path / "a.db"
    migrar(caminho)
    con = sqlite3.connect(caminho)
    assert con.execute("select max(versao) from schema_versao").fetchone()[0] == len(MIGRACOES)
    tabelas = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    assert {"clientes", "pedidos", "rastreio_eventos", "atendimentos", "mensagens", "acoes_operador"} <= tabelas


def test_migrar_duas_vezes_e_idempotente(tmp_path):
    migrar(tmp_path / "a.db")
    migrar(tmp_path / "a.db")
    con = sqlite3.connect(tmp_path / "a.db")
    assert con.execute("select count(*) from schema_versao").fetchone()[0] == len(MIGRACOES)


def test_versoes_sao_sequenciais_a_partir_de_1():
    assert [v for v, _ in MIGRACOES] == list(range(1, len(MIGRACOES) + 1))


def test_conexao_usa_wal_e_chaves_estrangeiras(tmp_path):
    migrar(tmp_path / "a.db")
    con = abrir(tmp_path / "a.db")
    assert con.execute("pragma journal_mode").fetchone()[0].lower() == "wal"
    assert con.execute("pragma foreign_keys").fetchone()[0] == 1


def test_mensagem_sem_atendimento_e_rejeitada_pelo_banco(tmp_path):
    migrar(tmp_path / "a.db")
    con = abrir(tmp_path / "a.db")
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("insert into mensagens(atendimento_id, autor, texto, criado_em) values('x','CLIENTE','t','now')")
