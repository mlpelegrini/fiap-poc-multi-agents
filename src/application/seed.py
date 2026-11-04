"""Seed FICTICIA e deterministica de clientes, pedidos e rastreio, derivada das linhas do CSV (somente leitura).

Nada aqui e dado pessoal real: nomes saem de listas fixas e a semente decide tudo (sha256, nunca `hash()`).
Regras de coerencia com o problema do chamado:
- cada chamado origina um pedido do mesmo cliente, produto, preco e data de compra;
- classes diferentes de `entrega` (defeito, divergente, devolucao, ...) pressupoem produto em maos: ENTREGUE;
- `entrega`: o CSV nao diz se o pedido chegou, entao o status e sorteado de forma deterministica. Isso pode
  deixar pedido e relato em conflito de proposito; o fluxo deve tratar como lacuna `conflitante`, nao esconder;
- cada cliente ganha 1 pedido extra AGUARDANDO_ENTREGA (sem chamado), para perguntas de status.
"""
import hashlib
from datetime import date, timedelta

from pydantic import BaseModel

from src.domain.atendimento import Cliente, EventoRastreio, Pedido, StatusPedido

REFERENCIA = date(2026, 10, 20)     # ultima data de abertura do CSV: "hoje" ficticio da seed

_NOMES = ["Ana", "Bruno", "Carla", "Diego", "Elisa", "Fabio", "Gabriela", "Hugo", "Isabela", "Joao", "Karen", "Lucas",
          "Marina", "Nicolas", "Olivia", "Paulo", "Queila", "Rafael", "Sabrina", "Tiago", "Ursula", "Vitor", "Wanda",
          "Yuri", "Zilda"]
_SOBRENOMES = ["Almeida", "Barros", "Campos", "Duarte", "Esteves", "Fontes", "Guedes", "Henrique", "Ibrahim", "Jardim",
               "Klein", "Lopes", "Moura", "Nogueira", "Oliveira", "Pacheco", "Queiroz", "Ramos", "Siqueira", "Tavares"]


class LinhaSeed(BaseModel):
    chamado_id: str
    cliente_id: str
    tipo_cliente: str
    produto: str
    categoria: str
    vendedor: str
    tipo_vendedor: str
    valor_centavos: int
    data_compra: str
    classe: str


class DadosSeed(BaseModel):
    clientes: list[Cliente]
    pedidos: list[Pedido]
    rastreio: list[EventoRastreio]


def _h(semente: int, chave: str) -> int:
    return int(hashlib.sha256(f"{semente}:{chave}".encode()).hexdigest(), 16)


def _id_pedido(semente: int, chave: str) -> str:
    return "PED-" + hashlib.sha256(f"{semente}:pedido:{chave}".encode()).hexdigest()[:8].upper()


def _rastreio(pedido_id: str, inicio: date, status: StatusPedido, h: int) -> list[EventoRastreio]:
    dias = [("Pedido confirmado", 0), ("Pedido postado pelo vendedor", 1), ("Em transporte", 2 + h % 2)]
    if status is StatusPedido.ENTREGUE:
        dias.append(("Entregue ao destinatário", 4 + h % 5))
    return [EventoRastreio(pedido_id=pedido_id, data=(inicio + timedelta(days=d)).isoformat(), descricao=txt)
            for txt, d in dias]


def construir_seed(linhas: list[LinhaSeed], semente: int = 42) -> DadosSeed:
    clientes: dict[str, Cliente] = {}
    pedidos: list[Pedido] = []
    rastreio: list[EventoRastreio] = []
    usados: set[str] = set()

    def novo_id(chave: str) -> str:
        ident, n = _id_pedido(semente, chave), 0
        while ident in usados:           # colisao de 32 bits: improvavel, mas nunca silenciosa
            n += 1
            ident = _id_pedido(semente, f"{chave}#{n}")
        usados.add(ident)
        return ident

    for l in sorted(linhas, key=lambda x: x.chamado_id):
        if l.cliente_id not in clientes:
            h = _h(semente, f"nome:{l.cliente_id}")
            nome = f"{_NOMES[h % len(_NOMES)]} {_SOBRENOMES[(h // 97) % len(_SOBRENOMES)]}"
            clientes[l.cliente_id] = Cliente(id=l.cliente_id, nome=nome, tipo=l.tipo_cliente)
        h = _h(semente, f"status:{l.chamado_id}")
        status = (StatusPedido.AGUARDANDO_ENTREGA if h % 2 else StatusPedido.ENTREGUE) if l.classe == "entrega" \
            else StatusPedido.ENTREGUE
        p = Pedido(id=novo_id(l.chamado_id), cliente_id=l.cliente_id, produto=l.produto, valor_centavos=l.valor_centavos,
                   data_compra=l.data_compra, status=status, vendedor=l.vendedor, tipo_vendedor=l.tipo_vendedor,
                   categoria=l.categoria, origem_chamado_id=l.chamado_id)
        pedidos.append(p)
        rastreio += _rastreio(p.id, date.fromisoformat(l.data_compra), status, h)

    catalogo = sorted({l.produto: l for l in sorted(linhas, key=lambda x: x.chamado_id)}.values(),
                      key=lambda l: l.produto)
    for cid in sorted(clientes):
        h = _h(semente, f"extra:{cid}")
        base = catalogo[h % len(catalogo)]
        inicio = REFERENCIA - timedelta(days=3 + h % 7)
        p = Pedido(id=novo_id(f"extra:{cid}"), cliente_id=cid, produto=base.produto, valor_centavos=base.valor_centavos,
                   data_compra=inicio.isoformat(), status=StatusPedido.AGUARDANDO_ENTREGA, vendedor=base.vendedor,
                   tipo_vendedor=base.tipo_vendedor, categoria=base.categoria)
        pedidos.append(p)
        rastreio += _rastreio(p.id, inicio, p.status, h)
    return DadosSeed(clientes=sorted(clientes.values(), key=lambda c: c.id), pedidos=pedidos, rastreio=rastreio)


def gravar_seed(dados: DadosSeed, clientes, pedidos) -> None:
    """Grava a seed nas portas de repositorio (`ClienteRepository` e `PedidoRepository`)."""
    for c in dados.clientes:
        clientes.salvar(c)
    for p in dados.pedidos:
        pedidos.salvar(p)
    pedidos.salvar_rastreio(dados.rastreio)
