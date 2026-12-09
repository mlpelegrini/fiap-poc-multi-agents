"""Repositorios SQLite (implementam src/ports/repositorios.py)."""
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from src.adapters.sqlite_db import abrir, migrar
from src.domain.atendimento import (
    AcaoOperador,
    Atendimento,
    Autor,
    Cliente,
    EstadoProposta,
    EventoRastreio,
    Mensagem,
    Modo,
    Pedido,
    Proposta,
    StatusAtendimento,
    StatusPedido,
    TipoAcao,
    novo_protocolo,
)
from src.domain.errors import AtendimentoInexistente, ConflitoDeVersao


class _Base:
    def __init__(self, caminho: Path | str):
        self._caminho = caminho

    def _con(self) -> sqlite3.Connection:
        return abrir(self._caminho)


class ClientesSqlite(_Base):
    def salvar(self, c: Cliente) -> None:
        with closing(self._con()) as con:
            con.execute("insert into clientes(id, nome, tipo) values(?,?,?)"
                        " on conflict(id) do update set nome=excluded.nome, tipo=excluded.tipo", (c.id, c.nome, c.tipo))

    def obter(self, cliente_id: str) -> Cliente | None:
        with closing(self._con()) as con:
            r = con.execute("select * from clientes where id=?", (cliente_id,)).fetchone()
        return Cliente(**dict(r)) if r else None

    def listar(self) -> list[Cliente]:
        with closing(self._con()) as con:
            return [Cliente(**dict(r)) for r in con.execute("select * from clientes order by id")]


def _pedido(r: sqlite3.Row) -> Pedido:
    return Pedido(**{**dict(r), "status": StatusPedido(r["status"])})


class PedidosSqlite(_Base):
    def salvar(self, p: Pedido) -> None:
        with closing(self._con()) as con:
            con.execute(
                "insert into pedidos(id, cliente_id, produto, valor_centavos, data_compra, status, vendedor,"
                " tipo_vendedor, categoria, origem_chamado_id) values(?,?,?,?,?,?,?,?,?,?)"
                " on conflict(id) do update set cliente_id=excluded.cliente_id, produto=excluded.produto,"
                " valor_centavos=excluded.valor_centavos, data_compra=excluded.data_compra, status=excluded.status,"
                " vendedor=excluded.vendedor, tipo_vendedor=excluded.tipo_vendedor, categoria=excluded.categoria,"
                " origem_chamado_id=excluded.origem_chamado_id",
                (p.id, p.cliente_id, p.produto, p.valor_centavos, p.data_compra, p.status.value, p.vendedor,
                 p.tipo_vendedor, p.categoria, p.origem_chamado_id))

    def salvar_rastreio(self, eventos: list[EventoRastreio]) -> None:
        with closing(self._con()) as con:
            con.execute("begin")
            con.executemany("insert or ignore into rastreio_eventos(pedido_id, data, descricao) values(?,?,?)",
                            [(e.pedido_id, e.data, e.descricao) for e in eventos])
            con.execute("commit")

    def listar(self, cliente_id: str, status: StatusPedido | None = None) -> list[Pedido]:
        sql, args = "select * from pedidos where cliente_id=?", [cliente_id]
        if status is not None:
            sql, args = sql + " and status=?", args + [status.value]
        with closing(self._con()) as con:
            return [_pedido(r) for r in con.execute(sql + " order by data_compra desc, id desc", args)]

    def obter(self, pedido_id: str, cliente_id: str) -> Pedido | None:
        with closing(self._con()) as con:
            r = con.execute("select * from pedidos where id=? and cliente_id=?", (pedido_id, cliente_id)).fetchone()
        return _pedido(r) if r else None

    def rastreio(self, pedido_id: str, cliente_id: str) -> list[EventoRastreio]:
        with closing(self._con()) as con:
            rs = con.execute(
                "select r.pedido_id, r.data, r.descricao from rastreio_eventos r join pedidos p on p.id=r.pedido_id"
                " where r.pedido_id=? and p.cliente_id=? order by r.data, r.id", (pedido_id, cliente_id))
            return [EventoRastreio(**dict(r)) for r in rs]


def _atendimento(r: sqlite3.Row) -> Atendimento:
    return Atendimento(**{**dict(r), "status": StatusAtendimento(r["status"]), "modo": Modo(r["modo"])})


class AtendimentosSqlite(_Base):
    def __init__(self, caminho: Path | str):
        super().__init__(caminho)
        self._gerar = novo_protocolo

    def definir_gerador(self, gerador) -> None:
        self._gerar = gerador

    def criar(self, cliente_id: str, pedido_id: str | None) -> Atendimento:
        for _ in range(10):
            a = Atendimento(id=self._gerar(), cliente_id=cliente_id, pedido_id=pedido_id)
            try:
                with closing(self._con()) as con:
                    con.execute(
                        "insert into atendimentos(id, cliente_id, pedido_id, status, modo, operador_id, versao,"
                        " criado_em, atualizado_em) values(?,?,?,?,?,?,?,?,?)",
                        (a.id, a.cliente_id, a.pedido_id, a.status.value, a.modo.value, a.operador_id, a.versao,
                         a.criado_em, a.atualizado_em))
                return a
            except sqlite3.IntegrityError as e:
                if "atendimentos.id" not in str(e) and "UNIQUE" not in str(e):
                    raise
        raise RuntimeError("nao foi possivel gerar protocolo unico")

    def obter(self, atendimento_id: str) -> Atendimento | None:
        with closing(self._con()) as con:
            r = con.execute("select * from atendimentos where id=?", (atendimento_id,)).fetchone()
        return _atendimento(r) if r else None

    def obter_do_cliente(self, atendimento_id: str, cliente_id: str) -> Atendimento | None:
        with closing(self._con()) as con:
            r = con.execute("select * from atendimentos where id=? and cliente_id=?",
                            (atendimento_id, cliente_id)).fetchone()
        return _atendimento(r) if r else None

    def listar_do_cliente(self, cliente_id: str) -> list[Atendimento]:
        with closing(self._con()) as con:
            return [_atendimento(r) for r in con.execute(
                "select * from atendimentos where cliente_id=? order by criado_em desc, id desc", (cliente_id,))]

    def listar(self, status: StatusAtendimento | None = None, busca: str | None = None) -> list[Atendimento]:
        cond, args = [], []
        if status is not None:
            cond.append("status=?")
            args.append(status.value)
        if busca:
            cond.append("lower(id) like ? escape '\\'")
            args.append("%" + busca.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        where = (" where " + " and ".join(cond)) if cond else ""
        # where só junta fragmentos constantes; todo valor vai por parâmetro (?)
        sql = "select * from atendimentos" + where + " order by atualizado_em desc, id desc"  # nosec B608
        with closing(self._con()) as con:
            return [_atendimento(r) for r in con.execute(sql, args)]

    def salvar(self, a: Atendimento, versao_esperada: int) -> None:
        with closing(self._con()) as con:
            cur = con.execute(
                "update atendimentos set status=?, modo=?, operador_id=?, versao=?, atualizado_em=?, pedido_id=?"
                " where id=? and versao=?",
                (a.status.value, a.modo.value, a.operador_id, a.versao, a.atualizado_em, a.pedido_id, a.id,
                 versao_esperada))
            if cur.rowcount == 0:
                existe = con.execute("select 1 from atendimentos where id=?", (a.id,)).fetchone()
                if not existe:
                    raise AtendimentoInexistente(a.id)
                raise ConflitoDeVersao(a.id)

    def adicionar_mensagem(self, m: Mensagem) -> Mensagem:
        try:
            with closing(self._con()) as con:
                cur = con.execute(
                    "insert into mensagens(atendimento_id, autor, texto, criado_em, meta_json) values(?,?,?,?,?)",
                    (m.atendimento_id, m.autor.value, m.texto, m.criado_em,
                     None if m.meta is None else json.dumps(m.meta, ensure_ascii=False)))
                return m.model_copy(update={"id": cur.lastrowid})
        except sqlite3.IntegrityError as e:
            raise AtendimentoInexistente(m.atendimento_id) from e

    def mensagens(self, atendimento_id: str) -> list[Mensagem]:
        with closing(self._con()) as con:
            return [Mensagem(id=r["id"], atendimento_id=r["atendimento_id"], autor=Autor(r["autor"]), texto=r["texto"],
                             criado_em=r["criado_em"], meta=json.loads(r["meta_json"]) if r["meta_json"] else None)
                    for r in con.execute(
                "select id, atendimento_id, autor, texto, criado_em, meta_json from mensagens"
                " where atendimento_id=? order by id", (atendimento_id,))]

    def registrar_acao(self, a: AcaoOperador) -> None:
        try:
            with closing(self._con()) as con:
                con.execute(
                    "insert into acoes_operador(atendimento_id, operador, tipo, justificativa, original_json,"
                    " editado_json, orientacao, criado_em) values(?,?,?,?,?,?,?,?)",
                    (a.atendimento_id, a.operador, a.tipo.value, a.justificativa,
                     None if a.original is None else json.dumps(a.original, ensure_ascii=False),
                     None if a.editado is None else json.dumps(a.editado, ensure_ascii=False), a.orientacao,
                     a.criado_em))
        except sqlite3.IntegrityError as e:
            raise AtendimentoInexistente(a.atendimento_id) from e

    def acoes(self, atendimento_id: str) -> list[AcaoOperador]:
        with closing(self._con()) as con:
            rs = con.execute("select * from acoes_operador where atendimento_id=? order by id", (atendimento_id,))
            return [AcaoOperador(
                atendimento_id=r["atendimento_id"], operador=r["operador"], tipo=TipoAcao(r["tipo"]),
                justificativa=r["justificativa"], orientacao=r["orientacao"], criado_em=r["criado_em"],
                original=json.loads(r["original_json"]) if r["original_json"] else None,
                editado=json.loads(r["editado_json"]) if r["editado_json"] else None) for r in rs]


    def salvar_proposta(self, p: Proposta) -> Proposta:
        try:
            with closing(self._con()) as con:
                cur = con.execute(
                    "insert into propostas(atendimento_id, execucao, conteudo_json, estado, criado_em) values(?,?,?,?,?)",
                    (p.atendimento_id, p.execucao, json.dumps(p.conteudo, ensure_ascii=False), p.estado.value, p.criado_em))
                return p.model_copy(update={"id": cur.lastrowid})
        except sqlite3.IntegrityError as e:
            raise AtendimentoInexistente(p.atendimento_id) from e

    def proposta_pendente(self, atendimento_id: str) -> Proposta | None:
        with closing(self._con()) as con:
            r = con.execute("select * from propostas where atendimento_id=? and estado=? order by id desc limit 1",
                            (atendimento_id, EstadoProposta.PENDENTE.value)).fetchone()
        if r is None:
            return None
        return Proposta(id=r["id"], atendimento_id=r["atendimento_id"], execucao=r["execucao"],
                        conteudo=json.loads(r["conteudo_json"]), estado=EstadoProposta(r["estado"]),
                        criado_em=r["criado_em"])

    def resolver_proposta(self, proposta_id: int, estado: EstadoProposta) -> None:
        with closing(self._con()) as con:
            con.execute("update propostas set estado=? where id=?", (estado.value, proposta_id))


@dataclass
class Repositorios:
    clientes: ClientesSqlite
    pedidos: PedidosSqlite
    atendimentos: AtendimentosSqlite


def criar_repositorios_sqlite(caminho: Path | str) -> Repositorios:
    migrar(caminho)
    return Repositorios(ClientesSqlite(caminho), PedidosSqlite(caminho), AtendimentosSqlite(caminho))
