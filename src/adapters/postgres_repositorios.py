"""Repositorios PostgreSQL (implementam src/ports/repositorios.py; mesmo contrato dos SQLite)."""
import json

from psycopg import errors

from src.adapters.postgres_db import PostgresBanco
from src.adapters.sqlite_repositorios import Repositorios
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


def _json(valor) -> str | None:
    return None if valor is None else json.dumps(valor, ensure_ascii=False)


class _Base:
    def __init__(self, banco: PostgresBanco):
        self._banco = banco

    def _con(self):
        return self._banco.conexao()


class ClientesPostgres(_Base):
    def salvar(self, c: Cliente) -> None:
        with self._con() as con:
            con.execute("insert into clientes(id, nome, tipo) values(%s,%s,%s)"
                        " on conflict(id) do update set nome=excluded.nome, tipo=excluded.tipo", (c.id, c.nome, c.tipo))

    def obter(self, cliente_id: str) -> Cliente | None:
        with self._con() as con:
            r = con.execute("select * from clientes where id=%s", (cliente_id,)).fetchone()
        return Cliente(**r) if r else None

    def listar(self) -> list[Cliente]:
        with self._con() as con:
            return [Cliente(**r) for r in con.execute("select * from clientes order by id")]


def _pedido(r: dict) -> Pedido:
    return Pedido(**{**r, "status": StatusPedido(r["status"])})


class PedidosPostgres(_Base):
    def salvar(self, p: Pedido) -> None:
        with self._con() as con:
            con.execute(
                "insert into pedidos(id, cliente_id, produto, valor_centavos, data_compra, status, vendedor,"
                " tipo_vendedor, categoria, origem_chamado_id) values(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " on conflict(id) do update set cliente_id=excluded.cliente_id, produto=excluded.produto,"
                " valor_centavos=excluded.valor_centavos, data_compra=excluded.data_compra, status=excluded.status,"
                " vendedor=excluded.vendedor, tipo_vendedor=excluded.tipo_vendedor, categoria=excluded.categoria,"
                " origem_chamado_id=excluded.origem_chamado_id",
                (p.id, p.cliente_id, p.produto, p.valor_centavos, p.data_compra, p.status.value, p.vendedor,
                 p.tipo_vendedor, p.categoria, p.origem_chamado_id))

    def salvar_rastreio(self, eventos: list[EventoRastreio]) -> None:
        with self._con() as con, con.cursor() as cur:
            cur.executemany("insert into rastreio_eventos(pedido_id, data, descricao) values(%s,%s,%s)"
                            " on conflict do nothing", [(e.pedido_id, e.data, e.descricao) for e in eventos])

    def listar(self, cliente_id: str, status: StatusPedido | None = None) -> list[Pedido]:
        sql, args = "select * from pedidos where cliente_id=%s", [cliente_id]
        if status is not None:
            sql, args = sql + " and status=%s", args + [status.value]
        with self._con() as con:
            return [_pedido(r) for r in con.execute(sql + " order by data_compra desc, id desc", args)]

    def obter(self, pedido_id: str, cliente_id: str) -> Pedido | None:
        with self._con() as con:
            r = con.execute("select * from pedidos where id=%s and cliente_id=%s", (pedido_id, cliente_id)).fetchone()
        return _pedido(r) if r else None

    def rastreio(self, pedido_id: str, cliente_id: str) -> list[EventoRastreio]:
        with self._con() as con:
            rs = con.execute(
                "select r.pedido_id, r.data, r.descricao from rastreio_eventos r join pedidos p on p.id=r.pedido_id"
                " where r.pedido_id=%s and p.cliente_id=%s order by r.data, r.id", (pedido_id, cliente_id))
            return [EventoRastreio(**r) for r in rs]


def _atendimento(r: dict) -> Atendimento:
    return Atendimento(**{**r, "status": StatusAtendimento(r["status"]), "modo": Modo(r["modo"])})


def _proposta(r: dict) -> Proposta:
    return Proposta(id=r["id"], atendimento_id=r["atendimento_id"], execucao=r["execucao"],
                    conteudo=json.loads(r["conteudo_json"]), estado=EstadoProposta(r["estado"]), criado_em=r["criado_em"])


class AtendimentosPostgres(_Base):
    def __init__(self, banco: PostgresBanco):
        super().__init__(banco)
        self._gerar = novo_protocolo

    def definir_gerador(self, gerador) -> None:
        self._gerar = gerador

    def criar(self, cliente_id: str, pedido_id: str | None) -> Atendimento:
        for _ in range(10):
            a = Atendimento(id=self._gerar(), cliente_id=cliente_id, pedido_id=pedido_id)
            with self._con() as con:
                # "do nothing" em vez de capturar o erro: a transacao segue valida e o protocolo repetido so nao entra
                cur = con.execute(
                    "insert into atendimentos(id, cliente_id, pedido_id, status, modo, operador_id, versao,"
                    " criado_em, atualizado_em) values(%s,%s,%s,%s,%s,%s,%s,%s,%s) on conflict(id) do nothing",
                    (a.id, a.cliente_id, a.pedido_id, a.status.value, a.modo.value, a.operador_id, a.versao,
                     a.criado_em, a.atualizado_em))
                if cur.rowcount == 1:
                    return a
        raise RuntimeError("nao foi possivel gerar protocolo unico")

    def obter(self, atendimento_id: str) -> Atendimento | None:
        with self._con() as con:
            r = con.execute("select * from atendimentos where id=%s", (atendimento_id,)).fetchone()
        return _atendimento(r) if r else None

    def obter_do_cliente(self, atendimento_id: str, cliente_id: str) -> Atendimento | None:
        with self._con() as con:
            r = con.execute("select * from atendimentos where id=%s and cliente_id=%s",
                            (atendimento_id, cliente_id)).fetchone()
        return _atendimento(r) if r else None

    def listar_do_cliente(self, cliente_id: str) -> list[Atendimento]:
        with self._con() as con:
            return [_atendimento(r) for r in con.execute(
                "select * from atendimentos where cliente_id=%s order by criado_em desc, id desc", (cliente_id,))]

    def listar(self, status: StatusAtendimento | None = None, busca: str | None = None) -> list[Atendimento]:
        cond, args = [], []
        if status is not None:
            cond.append("status=%s")
            args.append(status.value)
        if busca:
            cond.append("lower(id) like %s escape '\\'")
            args.append("%" + busca.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        where = (" where " + " and ".join(cond)) if cond else ""
        # where só junta fragmentos constantes; todo valor vai por parâmetro (%s)
        sql = "select * from atendimentos" + where + " order by atualizado_em desc, id desc"  # nosec B608
        with self._con() as con:
            return [_atendimento(r) for r in con.execute(sql, args)]

    def salvar(self, a: Atendimento, versao_esperada: int) -> None:
        with self._con() as con:
            # READ COMMITTED: um update concorrente na mesma linha espera o primeiro e reavalia o "versao=%s" (0 linhas)
            cur = con.execute(
                "update atendimentos set status=%s, modo=%s, operador_id=%s, versao=%s, atualizado_em=%s, pedido_id=%s"
                " where id=%s and versao=%s",
                (a.status.value, a.modo.value, a.operador_id, a.versao, a.atualizado_em, a.pedido_id, a.id,
                 versao_esperada))
            if cur.rowcount == 0:
                if con.execute("select 1 from atendimentos where id=%s", (a.id,)).fetchone() is None:
                    raise AtendimentoInexistente(a.id)
                raise ConflitoDeVersao(a.id)

    def adicionar_mensagem(self, m: Mensagem) -> Mensagem:
        try:
            with self._con() as con:
                r = con.execute(
                    "insert into mensagens(atendimento_id, autor, texto, criado_em, meta_json) values(%s,%s,%s,%s,%s)"
                    " returning id", (m.atendimento_id, m.autor.value, m.texto, m.criado_em, _json(m.meta))).fetchone()
            return m.model_copy(update={"id": r["id"]})
        except errors.ForeignKeyViolation as e:
            raise AtendimentoInexistente(m.atendimento_id) from e

    def mensagens(self, atendimento_id: str) -> list[Mensagem]:
        with self._con() as con:
            return [Mensagem(id=r["id"], atendimento_id=r["atendimento_id"], autor=Autor(r["autor"]), texto=r["texto"],
                             criado_em=r["criado_em"], meta=json.loads(r["meta_json"]) if r["meta_json"] else None)
                    for r in con.execute(
                "select id, atendimento_id, autor, texto, criado_em, meta_json from mensagens"
                " where atendimento_id=%s order by id", (atendimento_id,))]

    def registrar_acao(self, a: AcaoOperador) -> None:
        try:
            with self._con() as con:
                con.execute(
                    "insert into acoes_operador(atendimento_id, operador, tipo, justificativa, original_json,"
                    " editado_json, orientacao, criado_em) values(%s,%s,%s,%s,%s,%s,%s,%s)",
                    (a.atendimento_id, a.operador, a.tipo.value, a.justificativa, _json(a.original), _json(a.editado),
                     a.orientacao, a.criado_em))
        except errors.ForeignKeyViolation as e:
            raise AtendimentoInexistente(a.atendimento_id) from e

    def acoes(self, atendimento_id: str) -> list[AcaoOperador]:
        with self._con() as con:
            rs = con.execute("select * from acoes_operador where atendimento_id=%s order by id", (atendimento_id,))
            return [AcaoOperador(
                atendimento_id=r["atendimento_id"], operador=r["operador"], tipo=TipoAcao(r["tipo"]),
                justificativa=r["justificativa"], orientacao=r["orientacao"], criado_em=r["criado_em"],
                original=json.loads(r["original_json"]) if r["original_json"] else None,
                editado=json.loads(r["editado_json"]) if r["editado_json"] else None) for r in rs]

    def salvar_proposta(self, p: Proposta) -> Proposta:
        try:
            with self._con() as con:
                r = con.execute(
                    "insert into propostas(atendimento_id, execucao, conteudo_json, estado, criado_em)"
                    " values(%s,%s,%s,%s,%s) returning id",
                    (p.atendimento_id, p.execucao, _json(p.conteudo), p.estado.value, p.criado_em)).fetchone()
            return p.model_copy(update={"id": r["id"]})
        except errors.ForeignKeyViolation as e:
            raise AtendimentoInexistente(p.atendimento_id) from e

    def proposta_pendente(self, atendimento_id: str) -> Proposta | None:
        with self._con() as con:
            r = con.execute("select * from propostas where atendimento_id=%s and estado=%s order by id desc limit 1",
                            (atendimento_id, EstadoProposta.PENDENTE.value)).fetchone()
        return _proposta(r) if r else None

    def resolver_proposta(self, proposta_id: int, estado: EstadoProposta) -> None:
        with self._con() as con:
            con.execute("update propostas set estado=%s where id=%s", (estado.value, proposta_id))


def criar_repositorios_postgres(banco: PostgresBanco) -> Repositorios:
    banco.migrar()
    return Repositorios(ClientesPostgres(banco), PedidosPostgres(banco), AtendimentosPostgres(banco))
