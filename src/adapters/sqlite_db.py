"""Conexao SQLite (WAL, chaves estrangeiras) e migracoes de schema versionadas em codigo.

Cada operacao abre sua propria conexao: seguro entre threads, e o WAL deixa leitores (operador) e
escritor (cliente) trabalharem ao mesmo tempo. O arquivo .db e derivado (recriado pela seed).
"""
import sqlite3
from pathlib import Path

_V1 = """
create table clientes(id text primary key, nome text not null, tipo text not null default 'padrao');
create table pedidos(
  id text primary key, cliente_id text not null references clientes(id), produto text not null,
  valor_centavos integer not null, data_compra text not null, status text not null,
  vendedor text, tipo_vendedor text, categoria text, origem_chamado_id text);
create index ix_pedidos_cliente on pedidos(cliente_id, data_compra);
create table rastreio_eventos(
  id integer primary key autoincrement, pedido_id text not null references pedidos(id),
  data text not null, descricao text not null);
create table atendimentos(
  id text primary key, cliente_id text not null references clientes(id), pedido_id text references pedidos(id),
  status text not null, modo text not null, operador_id text, versao integer not null,
  criado_em text not null, atualizado_em text not null);
create index ix_atend_cliente on atendimentos(cliente_id);
create table mensagens(
  id integer primary key autoincrement, atendimento_id text not null references atendimentos(id),
  autor text not null, texto text not null, criado_em text not null);
create index ix_msg_atend on mensagens(atendimento_id, id);
create table acoes_operador(
  id integer primary key autoincrement, atendimento_id text not null references atendimentos(id),
  operador text not null, tipo text not null, justificativa text not null,
  original_json text, editado_json text, orientacao text, criado_em text not null);
"""

# Lista append-only: nunca editar uma versao ja publicada; acrescentar a proxima.
_V2 = """
alter table mensagens add column meta_json text;
create table propostas(
  id integer primary key autoincrement, atendimento_id text not null references atendimentos(id),
  execucao text not null, conteudo_json text not null, estado text not null, criado_em text not null);
create index ix_propostas_atend on propostas(atendimento_id, estado, id);
"""

_V3 = """
create table trace_eventos(
  id integer primary key autoincrement, ticket_id text not null, execucao text not null, ts text not null,
  agente text not null, etapa text not null, evento_json text not null);
create index ix_trace_ticket on trace_eventos(ticket_id, id);
create table eventos_ui(
  id integer primary key autoincrement, atendimento_id text not null, tipo text not null,
  dados_json text not null, ts text not null);
create index ix_eventos_atend on eventos_ui(atendimento_id, id);
"""

# Seed idempotente (fase 3): rodar de novo nao duplica o rastreio.
_V4 = """
create unique index ux_rastreio on rastreio_eventos(pedido_id, data, descricao);
"""

MIGRACOES: list[tuple[int, str]] = [(1, _V1), (2, _V2), (3, _V3), (4, _V4)]


def abrir(caminho: Path | str) -> sqlite3.Connection:
    con = sqlite3.connect(str(caminho), timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("pragma journal_mode=wal")
    con.execute("pragma foreign_keys=on")
    con.execute("pragma busy_timeout=30000")
    return con


def migrar(caminho: Path | str) -> None:
    Path(caminho).parent.mkdir(parents=True, exist_ok=True)
    con = abrir(caminho)
    try:
        con.execute("begin immediate")
        con.execute("create table if not exists schema_versao(versao integer primary key, aplicada_em text not null)")
        atual = con.execute("select coalesce(max(versao), 0) from schema_versao").fetchone()[0]
        for versao, sql in MIGRACOES:
            if versao > atual:
                for comando in (c for c in sql.split(";") if c.strip()):
                    con.execute(comando)
                con.execute("insert into schema_versao values(?, datetime('now'))", (versao,))
        con.execute("commit")
    except Exception:
        con.execute("rollback")
        raise
    finally:
        con.close()


def banco_acessivel(caminho: Path | str) -> bool:
    """Sonda de prontidao: o arquivo existe (nunca o cria), abre e ja tem o schema na versao mais recente."""
    try:
        uri = Path(caminho).resolve().as_uri() + "?mode=rw"
        con = sqlite3.connect(uri, uri=True, timeout=2)
        try:
            versao = con.execute("select coalesce(max(versao), 0) from schema_versao").fetchone()[0]
        finally:
            con.close()
    except sqlite3.Error:
        return False
    return versao == MIGRACOES[-1][0]

