"""Fluxo SSE: formato do protocolo, retomada por Last-Event-ID, filtros de visibilidade e encerramento."""
import asyncio

from src.adapters.sse import formatar_evento, parse_last_event_id, stream_eventos
from tests.fakes.eventos import EventosFake


class RequestFake:
    def __init__(self, desconecta_apos=None):
        self.chamadas, self._max = 0, desconecta_apos

    async def is_disconnected(self):
        self.chamadas += 1
        return self._max is not None and self.chamadas > self._max


async def coletar(gen, n):
    out = []
    async for chunk in gen:
        out.append(chunk)
        if len(out) >= n:
            break
    return out


def rodar(coro):
    return asyncio.run(coro)


def test_formato_do_evento_segue_o_protocolo_sse():
    bus = EventosFake()
    e = bus.publicar("A1", "mensagem", {"texto": "olá\nlinha"})
    s = formatar_evento(e)
    assert s == f'id: {e.id}\nevent: mensagem\ndata: {{"texto": "olá\\nlinha"}}\n\n'    # JSON em uma linha, sem quebrar o frame


def test_last_event_id_invalido_ou_ausente_vira_zero():
    assert parse_last_event_id(None) == 0 and parse_last_event_id("abc") == 0 and parse_last_event_id("-5") == 0
    assert parse_last_event_id("17") == 17


def test_entrega_o_historico_pendente_e_depois_os_novos_eventos():
    bus = EventosFake()
    bus.publicar("A1", "mensagem", {"n": 1})
    gen = stream_eventos(bus, RequestFake(), atendimento_id="A1", tipos={"mensagem"}, ultimo_id=0, espera=0.05)

    async def cena():
        primeiro = await gen.__anext__()
        bus.publicar("A1", "mensagem", {"n": 2})
        segundo = await gen.__anext__()
        return primeiro, segundo
    a, b = rodar(cena())
    assert '"n": 1' in a and '"n": 2' in b


def test_retomada_por_last_event_id_nao_repete_eventos():
    bus = EventosFake()
    e1 = bus.publicar("A1", "mensagem", {"n": 1})
    bus.publicar("A1", "mensagem", {"n": 2})
    gen = stream_eventos(bus, RequestFake(), "A1", {"mensagem"}, ultimo_id=e1.id, espera=0.05)
    assert '"n": 2' in rodar(coletar(gen, 1))[0]


def test_nao_entrega_eventos_de_outro_atendimento_nem_de_tipo_nao_permitido():
    bus = EventosFake()
    bus.publicar("A2", "mensagem", {"n": "outro atendimento"})
    bus.publicar("A1", "trace", {"n": "interno"})
    bus.publicar("A1", "mensagem", {"n": "ok"})
    gen = stream_eventos(bus, RequestFake(), "A1", {"mensagem", "status", "digitando"}, 0, espera=0.05)
    saida = rodar(coletar(gen, 1))[0]
    assert '"ok"' in saida and "outro" not in saida and "interno" not in saida


def test_sem_eventos_envia_batimento_para_manter_a_conexao():
    gen = stream_eventos(EventosFake(), RequestFake(), "A1", None, 0, espera=0.05)
    assert rodar(coletar(gen, 1))[0].startswith(":")


def test_encerra_quando_o_cliente_desconecta():
    gen = stream_eventos(EventosFake(), RequestFake(desconecta_apos=2), "A1", None, 0, espera=0.05)

    async def todos():
        return [c async for c in gen]
    saida = rodar(todos())
    assert len(saida) <= 3        # so batimentos, e a geracao termina sozinha


def test_encerra_quando_o_servidor_recebe_ctrl_c_mesmo_no_meio_da_espera():
    from src.adapters import sse
    gen = stream_eventos(EventosFake(), RequestFake(), "A1", None, 0, espera=30.0)      # espera longa: so a fatia a interrompe

    async def cena():
        tarefa = asyncio.create_task(_todos(gen))
        await asyncio.sleep(0.2)
        sse.ENCERRANDO.set()
        return await asyncio.wait_for(tarefa, timeout=3)
    try:
        assert rodar(cena()) == []        # terminou sem batimento e bem antes dos 30 s
    finally:
        sse.ENCERRANDO.clear()


async def _todos(gen):
    return [c async for c in gen]
