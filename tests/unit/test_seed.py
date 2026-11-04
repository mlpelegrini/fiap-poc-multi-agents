"""Seed ficticia e deterministica derivada do CSV (so leitura)."""
from pathlib import Path

from src.adapters.seed_csv import ler_linhas_seed
from src.application.seed import construir_seed
from src.domain.atendimento import StatusPedido

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"
LINHAS = ler_linhas_seed(CSV)


def test_le_uma_linha_por_chamado():
    assert len(LINHAS) == 200 and len({l.chamado_id for l in LINHAS}) == 200


def test_seed_e_deterministica():
    assert construir_seed(LINHAS, semente=7).model_dump() == construir_seed(LINHAS, semente=7).model_dump()
    assert construir_seed(LINHAS, semente=7).model_dump() != construir_seed(LINHAS, semente=8).model_dump()


def test_um_cliente_por_id_do_csv_e_um_pedido_por_chamado_com_preco_e_data_do_csv():
    s = construir_seed(LINHAS)
    assert len(s.clientes) == 98
    origens = {p.origem_chamado_id: p for p in s.pedidos if p.origem_chamado_id}
    assert set(origens) == {l.chamado_id for l in LINHAS}
    for l in LINHAS:
        p = origens[l.chamado_id]
        assert (p.cliente_id, p.valor_centavos, p.data_compra, p.produto) == (
            l.cliente_id, l.valor_centavos, l.data_compra, l.produto)


def test_pedidos_de_nao_entrega_ja_foram_entregues_e_os_de_entrega_variam():
    s = construir_seed(LINHAS)
    classe = {l.chamado_id: l.classe for l in LINHAS}
    por_origem = [(classe[p.origem_chamado_id], p.status) for p in s.pedidos if p.origem_chamado_id]
    assert all(st is StatusPedido.ENTREGUE for c, st in por_origem if c != "entrega")
    assert {st for c, st in por_origem if c == "entrega"} == {StatusPedido.ENTREGUE, StatusPedido.AGUARDANDO_ENTREGA}


def test_ids_de_pedido_unicos_e_nao_revelam_o_id_do_chamado():
    s = construir_seed(LINHAS)
    ids = [p.id for p in s.pedidos]
    assert len(ids) == len(set(ids)) and not any("R0" in i for i in ids)


def test_cada_cliente_tem_um_pedido_extra_aguardando_entrega_sem_origem():
    s = construir_seed(LINHAS)
    extras = [p for p in s.pedidos if p.origem_chamado_id is None]
    assert len(extras) == 98 and all(p.status is StatusPedido.AGUARDANDO_ENTREGA for p in extras)


def test_rastreio_coerente_com_o_status():
    s = construir_seed(LINHAS)
    por_pedido: dict[str, list] = {}
    for e in s.rastreio:
        por_pedido.setdefault(e.pedido_id, []).append(e)
    for p in s.pedidos:
        eventos = por_pedido[p.id]
        assert eventos[0].data == p.data_compra
        entregue = any("entregue" in e.descricao.lower() for e in eventos)
        assert entregue == (p.status is StatusPedido.ENTREGUE)
        assert [e.data for e in eventos] == sorted(e.data for e in eventos)


def test_nomes_sao_ficticios_e_preenchidos():
    s = construir_seed(LINHAS)
    assert all(c.nome.strip() for c in s.clientes)
