"""Repositorios em memoria so para testes (mesmo contrato dos adaptadores SQLite)."""
import threading
from dataclasses import dataclass

from src.domain.atendimento import (
    AcaoOperador,
    Atendimento,
    Cliente,
    EstadoProposta,
    EventoRastreio,
    Mensagem,
    Pedido,
    Proposta,
    novo_protocolo,
)
from src.domain.errors import AtendimentoInexistente, ConflitoDeVersao

_TRAVA = threading.RLock()


class ClientesFake:
    def __init__(self):
        self._d: dict[str, Cliente] = {}

    def salvar(self, cliente):
        with _TRAVA:
            self._d[cliente.id] = cliente

    def obter(self, cliente_id):
        return self._d.get(cliente_id)

    def listar(self):
        return sorted(self._d.values(), key=lambda c: c.id)


class PedidosFake:
    def __init__(self):
        self._p: dict[str, Pedido] = {}
        self._r: list[EventoRastreio] = []

    def salvar(self, pedido):
        with _TRAVA:
            self._p[pedido.id] = pedido

    def salvar_rastreio(self, eventos):
        with _TRAVA:
            self._r.extend(e for e in eventos if e not in self._r)     # idempotente, como os bancos

    def listar(self, cliente_id, status=None):
        ps = [p for p in self._p.values() if p.cliente_id == cliente_id and (status is None or p.status is status)]
        return sorted(ps, key=lambda p: (p.data_compra, p.id), reverse=True)

    def obter(self, pedido_id, cliente_id):
        p = self._p.get(pedido_id)
        return p if p and p.pertence_a(cliente_id) else None

    def rastreio(self, pedido_id, cliente_id):
        if self.obter(pedido_id, cliente_id) is None:
            return []
        return sorted((e for e in self._r if e.pedido_id == pedido_id), key=lambda e: e.data)


class AtendimentosFake:
    def __init__(self):
        self._a: dict[str, Atendimento] = {}
        self._m: list[Mensagem] = []
        self._acoes: list[AcaoOperador] = []
        self._props: list[Proposta] = []
        self._gerar = novo_protocolo

    def definir_gerador(self, gerador):
        self._gerar = gerador

    def criar(self, cliente_id, pedido_id):
        with _TRAVA:
            for _ in range(10):
                ident = self._gerar()
                if ident not in self._a:
                    a = Atendimento(id=ident, cliente_id=cliente_id, pedido_id=pedido_id)
                    self._a[ident] = a
                    return a
        raise RuntimeError("nao foi possivel gerar protocolo unico")

    def obter(self, atendimento_id):
        return self._a.get(atendimento_id)

    def obter_do_cliente(self, atendimento_id, cliente_id):
        a = self._a.get(atendimento_id)
        return a if a and a.cliente_id == cliente_id else None

    def listar_do_cliente(self, cliente_id):
        return sorted((a for a in self._a.values() if a.cliente_id == cliente_id),
                      key=lambda a: a.criado_em, reverse=True)

    def listar(self, status=None, busca=None):
        return sorted((a for a in self._a.values()
                       if (status is None or a.status is status) and (not busca or busca.lower() in a.id.lower())),
                      key=lambda a: a.atualizado_em, reverse=True)

    def salvar(self, atendimento, versao_esperada):
        with _TRAVA:
            atual = self._a.get(atendimento.id)
            if atual is None:
                raise AtendimentoInexistente(atendimento.id)
            if atual.versao != versao_esperada:
                raise ConflitoDeVersao(atendimento.id)
            self._a[atendimento.id] = atendimento

    def adicionar_mensagem(self, mensagem):
        with _TRAVA:
            if mensagem.atendimento_id not in self._a:
                raise AtendimentoInexistente(mensagem.atendimento_id)
            m = mensagem.model_copy(update={"id": len(self._m) + 1})
            self._m.append(m)
            return m

    def mensagens(self, atendimento_id):
        return [m for m in self._m if m.atendimento_id == atendimento_id]

    def registrar_acao(self, acao):
        with _TRAVA:
            if acao.atendimento_id not in self._a:
                raise AtendimentoInexistente(acao.atendimento_id)
            self._acoes.append(acao)

    def acoes(self, atendimento_id):
        return [a for a in self._acoes if a.atendimento_id == atendimento_id]

    def salvar_proposta(self, proposta):
        with _TRAVA:
            if proposta.atendimento_id not in self._a:
                raise AtendimentoInexistente(proposta.atendimento_id)
            p = proposta.model_copy(update={"id": len(self._props) + 1})
            self._props.append(p)
            return p

    def proposta_pendente(self, atendimento_id):
        pend = [p for p in self._props if p.atendimento_id == atendimento_id and p.estado is EstadoProposta.PENDENTE]
        return pend[-1] if pend else None

    def resolver_proposta(self, proposta_id, estado):
        with _TRAVA:
            self._props = [p.model_copy(update={"estado": estado}) if p.id == proposta_id else p for p in self._props]


@dataclass
class Repositorios:
    clientes: object
    pedidos: object
    atendimentos: object


def criar_repositorios_fake() -> Repositorios:
    return Repositorios(ClientesFake(), PedidosFake(), AtendimentosFake())
