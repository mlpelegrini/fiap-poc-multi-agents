"""Fixture do PostgreSQL de teste: um schema novo por teste (isolamento total), apagado no fim.

TEST_DATABASE_URL aponta para um Postgres (no CI, o service container; localmente, o do docker-compose.yml:
veja o cabecalho dele). Sem ela os casos Postgres sao pulados, exceto com
EXIGIR_POSTGRES=1 (o CI), em que a falta do banco reprova em vez de passar em silencio.
"""
import os
import uuid
from urllib.parse import quote

import pytest


@pytest.fixture
def banco_pg():
    url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not url:
        if os.environ.get("EXIGIR_POSTGRES") == "1":
            pytest.fail("EXIGIR_POSTGRES=1, mas TEST_DATABASE_URL não está definida")
        pytest.skip("TEST_DATABASE_URL não definida (casos PostgreSQL pulados)")
    import psycopg
    from psycopg import sql

    from src.adapters.postgres_db import PostgresBanco

    schema = "t_" + uuid.uuid4().hex[:12]
    with psycopg.connect(url, autocommit=True) as con:
        con.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
    separador = "&" if "?" in url else "?"           # continua URL postgresql://, como a DATABASE_URL de verdade
    banco = PostgresBanco(f"{url}{separador}options={quote(f'-csearch_path={schema}')}", max_conexoes=12)
    try:
        yield banco
    finally:
        banco.fechar()
        with psycopg.connect(url, autocommit=True) as con:
            con.execute(sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))
