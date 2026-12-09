"""Porta de eventos em tempo real: mesmo conjunto de testes contra o fake e os adaptadores SQLite e PostgreSQL."""
import threading
import time

import pytest

from src.adapters.sqlite_db import migrar
from src.adapters.sqlite_eventos import SqliteEventos
from tests.fakes.eventos import EventosFake


@pytest.fixture(params=["fake", "sqlite", "postgres"])
def eventos(request, tmp_path):
    if request.param == "fake":
        return EventosFake()
    if request.param == "postgres":
        from src.adapters.postgres_eventos import PostgresEventos
        banco = request.getfixturevalue("banco_pg")
        banco.migrar()
        return PostgresEventos(banco)
    migrar(tmp_path / "e.db")
    return SqliteEventos(tmp_path / "e.db")


def test_publicar_devolve_id_crescente_e_desde_zero_le_tudo_na_ordem(eventos):
    a = eventos.publicar("A1", "mensagem", {"n": 1})
    b = eventos.publicar("A1", "status", {"status": "RESPONDIDO"})
    assert 0 < a.id < b.id
    assert [(e.tipo, e.dados) for e in eventos.desde(0)] == [("mensagem", {"n": 1}), ("status", {"status": "RESPONDIDO"})]


def test_desde_so_devolve_os_mais_novos(eventos):
    a = eventos.publicar("A1", "mensagem", {})
    b = eventos.publicar("A1", "status", {})
    assert [e.id for e in eventos.desde(a.id)] == [b.id] and eventos.desde(b.id) == []


def test_filtra_por_atendimento_e_nunca_mistura(eventos):
    eventos.publicar("A1", "mensagem", {"x": "do A1"})
    eventos.publicar("A2", "mensagem", {"x": "do A2"})
    assert [e.dados["x"] for e in eventos.desde(0, atendimento_id="A1")] == ["do A1"]
    assert len(eventos.desde(0)) == 2        # visao do operador: todos


def test_filtra_por_tipos(eventos):
    eventos.publicar("A1", "trace", {"etapa": "classificacao"})
    eventos.publicar("A1", "mensagem", {})
    assert [e.tipo for e in eventos.desde(0, tipos={"mensagem", "status"})] == ["mensagem"]


def test_aguardar_retorna_de_imediato_se_ja_ha_evento_novo(eventos):
    eventos.publicar("A1", "mensagem", {})
    t0 = time.monotonic()
    assert eventos.aguardar(0, timeout=5) is True and time.monotonic() - t0 < 1


def test_aguardar_da_timeout_sem_eventos(eventos):
    assert eventos.aguardar(0, timeout=0.2) is False


def test_aguardar_acorda_quando_outra_thread_publica(eventos):
    threading.Timer(0.2, lambda: eventos.publicar("A1", "status", {})).start()
    t0 = time.monotonic()
    assert eventos.aguardar(0, timeout=5) is True and time.monotonic() - t0 < 3


def test_publicacoes_concorrentes_recebem_ids_unicos(eventos):
    ids, trava = [], threading.Lock()

    def pub():
        for _ in range(10):
            e = eventos.publicar("A1", "mensagem", {})
            with trava:
                ids.append(e.id)
    ts = [threading.Thread(target=pub) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(set(ids)) == 50 and [e.id for e in eventos.desde(0)] == sorted(ids)


def test_dados_com_unicode_sobrevivem(eventos):
    eventos.publicar("A1", "mensagem", {"texto": "Olá, você 😀"})
    assert eventos.desde(0)[0].dados["texto"] == "Olá, você 😀"
