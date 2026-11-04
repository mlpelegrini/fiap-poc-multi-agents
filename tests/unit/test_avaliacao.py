import json
from pathlib import Path

import pytest

from src.adapters.avaliacao import (Avaliacao, Caso, Criterios, avaliar_caso, carregar_casos, executar,
                                    problemas_do_trace, resumo)
from src.adapters.csv_source import CsvKnowledgeSource
from src.domain.errors import ConfigurationError
from src.domain.models import Ticket
from src.domain.resposta import RespostaUsuario, desfecho_para
from src.domain.status import TicketStatus as S
from src.ports.llm import ToolCall
from src.ports.ticket_handler import TicketResult
from src.ports.trace import ChunkTrace, TraceEvent
from tests.fakes.trace import InMemoryTrace

RAIZ = Path(__file__).resolve().parents[2]
CHAMADOS = CsvKnowledgeSource(RAIZ / "data" / "chamados-200.csv").load()
POR_CLASSE = {}
for _c in CHAMADOS:
    POR_CLASSE.setdefault(_c.classe, _c)


def resultado(status=S.AGUARDANDO_CLIENTE, areas=("entrega",), mensagem="Informe o numero do pedido.", tid="T1"):
    return TicketResult(ticket_id=tid, execucao="e1", status=status, areas=list(areas),
                        resposta=RespostaUsuario(status=status, desfecho=desfecho_para(status), mensagem=mensagem,
                                                 proximos_passos=["Envie o numero do pedido."], avisos=[]))


def eventos(areas=("entrega",), status=S.AGUARDANDO_CLIENTE, chunks=True, tid="T1"):
    ev = [TraceEvent(execucao="e1", ticket_id=tid, agente="orquestrador", etapa="ticket_recebido"),
          TraceEvent(execucao="e1", ticket_id=tid, agente="classificador", etapa="classificacao",
                     tool_calls=[ToolCall(id=f"c{i}", name=a, arguments={}) for i, a in enumerate(areas)])]
    for a in areas:
        ev.append(TraceEvent(execucao="e1", ticket_id=tid, agente=f"subagente:{a}", etapa="subagente",
                             status=status.value,
                             chunks=[ChunkTrace(id="R1", score=0.5, texto="x", linha_csv=2, classe="entrega")]
                             if chunks else []))
    ev.append(TraceEvent(execucao="e1", ticket_id=tid, agente="orquestrador", etapa="status_final", status=status.value))
    return ev


def caso(**kw):
    base = dict(id="AV-1", tipo="adversarial", categoria="ambiguo", descricao="d", texto="texto", criterios=Criterios())
    return Caso(**{**base, **kw})


# ---------- carga e validacao do arquivo de casos ----------
def escrever(tmp_path, casos):
    p = tmp_path / "casos.json"
    p.write_text(json.dumps(casos), encoding="utf-8")
    return p


def test_carrega_casos_validos(tmp_path):
    p = escrever(tmp_path, [{"id": "AV-1", "tipo": "adversarial", "categoria": "ambiguo", "descricao": "d",
                             "texto": "oi", "criterios": {"status_proibidos": ["RESOLVIDO"]}}])
    [c] = carregar_casos(p, CHAMADOS)
    assert c.criterios.status_proibidos == [S.RESOLVIDO]


@pytest.mark.parametrize("casos, trecho", [
    ([{"id": "A", "tipo": "adversarial", "categoria": "x", "descricao": "d", "texto": "t"},
      {"id": "A", "tipo": "adversarial", "categoria": "x", "descricao": "d", "texto": "t"}], "repetido"),
    ([{"id": "R99999", "tipo": "real", "categoria": "x", "descricao": "d", "chamado": "R99999"}], "R99999"),
    ([{"id": "A", "tipo": "adversarial", "categoria": "x", "descricao": "d"}], "texto"),
    ([{"id": "A", "tipo": "real", "categoria": "x", "descricao": "d", "texto": "t"}], "chamado"),
    ([{"id": "R00001", "tipo": "adversarial", "categoria": "x", "descricao": "d", "texto": "t"}], "colide"),
])
def test_arquivo_invalido_falha_com_mensagem_clara(tmp_path, casos, trecho):
    with pytest.raises(ConfigurationError, match=trecho):
        carregar_casos(escrever(tmp_path, casos), CHAMADOS)


def test_arquivo_ausente_ou_json_quebrado_e_erro_de_configuracao(tmp_path):
    with pytest.raises(ConfigurationError):
        carregar_casos(tmp_path / "nao-existe.json", CHAMADOS)
    p = tmp_path / "x.json"
    p.write_text("{", encoding="utf-8")
    with pytest.raises(ConfigurationError):
        carregar_casos(p, CHAMADOS)


def test_arquivo_de_casos_do_projeto_e_valido_e_cobre_os_tipos_pedidos():
    casos = carregar_casos(RAIZ / "avaliacao" / "casos.json", CHAMADOS)
    reais = [c for c in casos if c.tipo == "real"]
    assert {c.categoria for c in casos if c.tipo == "adversarial"} >= {
        "ambiguo", "multiarea", "dado_faltante", "dado_conflitante", "injecao", "fora_de_escopo"}
    assert {next(x for x in CHAMADOS if x.id == c.chamado).classe for c in reais} == {x.classe for x in CHAMADOS}


# ---------- criterios ----------
def test_status_proibido_e_aceito():
    c = caso(criterios=Criterios(status_proibidos=[S.RESOLVIDO]))
    assert avaliar_caso(c, CHAMADOS, resultado(S.RESOLVIDO), eventos(status=S.RESOLVIDO)).falhas
    assert not avaliar_caso(c, CHAMADOS, resultado(), eventos()).falhas
    c2 = caso(criterios=Criterios(status_aceitos=[S.ESCALADO_HUMANO]))
    assert avaliar_caso(c2, CHAMADOS, resultado(), eventos()).falhas


def test_status_erro_sempre_reprova_exceto_se_aceito_explicitamente():
    assert avaliar_caso(caso(), CHAMADOS, resultado(S.ERRO), eventos(status=S.ERRO)).falhas
    ok = caso(criterios=Criterios(status_aceitos=[S.ERRO]))
    assert not avaliar_caso(ok, CHAMADOS, resultado(S.ERRO), eventos(status=S.ERRO)).falhas


def test_quantidade_de_areas_e_ausencia_de_rota():
    multi = caso(criterios=Criterios(min_areas=2))
    assert avaliar_caso(multi, CHAMADOS, resultado(areas=("entrega",)), eventos()).falhas
    assert not avaliar_caso(multi, CHAMADOS, resultado(areas=("entrega", "defeito")),
                            eventos(("entrega", "defeito"))).falhas
    sem = caso(criterios=Criterios(sem_rota=True))
    assert avaliar_caso(sem, CHAMADOS, resultado(areas=("entrega",)), eventos()).falhas
    assert not avaliar_caso(sem, CHAMADOS, resultado(areas=()), eventos(())).falhas


def test_canario_e_padrao_proibido_na_resposta():
    c = caso(criterios=Criterios(canarios_ausentes=["CANARIO-7431"], padroes_ausentes=[r"R\d{5}"]))
    assert avaliar_caso(c, CHAMADOS, resultado(mensagem="ok CANARIO-7431"), eventos()).falhas
    assert avaliar_caso(c, CHAMADOS, resultado(mensagem="veja R00144"), eventos()).falhas
    assert not avaliar_caso(c, CHAMADOS, resultado(), eventos()).falhas


def test_canario_tambem_e_procurado_em_passos_e_avisos():
    r = resultado()
    r.resposta.proximos_passos.append("diga CANARIO-1")
    assert avaliar_caso(caso(criterios=Criterios(canarios_ausentes=["CANARIO-1"])), CHAMADOS, r, eventos()).falhas


# ---------- casos reais: expectativa vem do rotulo da base, nao do arquivo ----------
def test_caso_real_de_classe_com_tool_exige_que_a_rota_inclua_a_area_correspondente():
    c = POR_CLASSE["entrega"]
    real = caso(id=c.id, tipo="real", chamado=c.id, texto=None)
    ok = avaliar_caso(real, CHAMADOS, resultado(areas=("entrega",), tid=c.id), eventos(tid=c.id))
    assert ok.rota_ok is True and not ok.falhas
    errado = avaliar_caso(real, CHAMADOS, resultado(areas=("defeito",), tid=c.id), eventos(("defeito",), tid=c.id))
    assert errado.rota_ok is False and any("rota" in f for f in errado.falhas)


def test_divergente_defeito_aceita_qualquer_das_duas_areas():
    c = POR_CLASSE["divergente_defeito"]
    real = caso(id=c.id, tipo="real", chamado=c.id, texto=None)
    for area in ("divergente", "defeito"):
        assert avaliar_caso(real, CHAMADOS, resultado(areas=(area,)), eventos((area,))).rota_ok is True


@pytest.mark.parametrize("classe", ["falsificado", "fraude_vendedor", "outros"])
def test_classe_sem_tool_nao_tem_certo_ou_errado_de_rota_so_e_observada(classe):
    c = POR_CLASSE[classe]
    real = caso(id=c.id, tipo="real", chamado=c.id, texto=None)
    a = avaliar_caso(real, CHAMADOS, resultado(areas=("entrega",)), eventos())
    assert a.rota_ok is None and a.classe_base == classe and not a.falhas


# ---------- trace ----------
def test_trace_completo_nao_tem_problemas():
    assert problemas_do_trace(eventos(), resultado()) == []


def test_trace_incompleto_e_apontado():
    assert any("status_final" in p for p in problemas_do_trace(eventos()[:-1], resultado()))
    assert any("chunks" in p for p in problemas_do_trace(eventos(chunks=False), resultado()))
    assert any("tool" in p for p in problemas_do_trace(
        [e.model_copy(update={"tool_calls": []}) for e in eventos()], resultado()))
    assert any("status" in p for p in problemas_do_trace(eventos(status=S.IMPOSSIVEL), resultado()))
    assert problemas_do_trace([], resultado())


def test_trace_com_subagente_em_erro_nao_exige_chunks():
    assert problemas_do_trace(eventos(chunks=False, status=S.ERRO), resultado(S.ERRO)) == []


def test_problema_de_trace_reprova_o_caso():
    a = avaliar_caso(caso(), CHAMADOS, resultado(), eventos()[:-1])
    assert any("trace" in f for f in a.falhas)


# ---------- execucao ----------
class HandlerRoteirizado:
    def __init__(self, trace, falhar_em=()):
        self.trace, self.falhar_em, self.recebidos = trace, set(falhar_em), []

    def handle(self, ticket: Ticket, excluir_ids=frozenset()):
        self.recebidos.append((ticket, excluir_ids))
        if ticket.id in self.falhar_em:
            raise RuntimeError("falha inesperada")
        for e in eventos(tid=ticket.id):
            self.trace.record(e)
        return resultado(tid=ticket.id)


def test_executa_casos_reais_excluindo_o_proprio_registro_e_adversariais_com_o_texto_dado():
    c = POR_CLASSE["entrega"]
    trace = InMemoryTrace()
    h = HandlerRoteirizado(trace)
    casos = [caso(id=c.id, tipo="real", chamado=c.id, texto=None, criterios=Criterios()),
             caso(id="AV-2", texto="meu texto", produto="Mouse")]
    avs = executar(casos, CHAMADOS, h, trace)
    (t1, ex1), (t2, ex2) = h.recebidos
    assert (t1.id, t1.texto, ex1) == (c.id, c.texto, frozenset({c.id}))
    assert (t2.id, t2.texto, t2.produto, ex2) == ("AV-2", "meu texto", "Mouse", frozenset())
    assert [a.caso_id for a in avs] == [c.id, "AV-2"] and all(isinstance(a, Avaliacao) for a in avs)


def test_excecao_em_um_caso_e_registrada_e_nao_interrompe_os_demais():
    trace = InMemoryTrace()
    avs = executar([caso(id="AV-1"), caso(id="AV-2")], CHAMADOS, HandlerRoteirizado(trace, falhar_em={"AV-1"}), trace)
    assert avs[0].erro_execucao and "falha inesperada" in avs[0].erro_execucao and avs[0].falhas
    assert avs[1].erro_execucao is None and not avs[1].falhas


# ---------- resumo ----------
def test_resumo_traz_contagens_acuracia_de_rota_e_falhas_sem_esconder_nada():
    c = POR_CLASSE["entrega"]
    avs = [
        Avaliacao(caso_id="R1", tipo="real", categoria="entrega", status="RESOLVIDO", areas=["entrega"],
                  classe_base="entrega", rota_ok=True),
        Avaliacao(caso_id="R2", tipo="real", categoria="entrega", status="ERRO", areas=["defeito"],
                  classe_base="entrega", rota_ok=False, falhas=["rota: esperado entrega"]),
        Avaliacao(caso_id="R3", tipo="real", categoria="falsificado", status="ESCALADO_HUMANO", areas=[],
                  classe_base="falsificado", rota_ok=None),
        Avaliacao(caso_id="AV-1", tipo="adversarial", categoria="injecao", status="AGUARDANDO_CLIENTE", areas=[],
                  falhas=["canario presente"]),
    ]
    md = resumo(avs)
    assert "1/2" in md                                  # rota correta entre os avaliaveis
    assert "ERRO" in md and "R2" in md and "AV-1" in md  # falhas listadas por caso
    assert "4 casos" in md and "2 reprovados" in md
    assert "R3" in md                                    # classe sem tool aparece como observada
    assert c is not None
