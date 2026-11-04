"""Trace auditavel: cada passo deixa um evento; do trace se reconstroi por que cada caminho foi escolhido."""
import pytest

from src.domain.area import Area
from src.domain.errors import LLMError, TraceError
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM
from tests.fakes.trace import InMemoryTrace
from tests.unit.test_process_ticket import (TICKET, LLMQuebrado, _sistema_com, final, parecer, rota,
                                            sistema)


def etapas(trace):
    return [(e.etapa, e.agente) for e in trace.read("T1")]


def por_etapa(trace, etapa):
    return [e for e in trace.read("T1") if e.etapa == etapa]


def test_caminho_feliz_gera_um_evento_por_passo_na_ordem_do_fluxo():
    tr = InMemoryTrace()
    sistema([rota("entrega")], [parecer()], [final()], trace=tr)[0].run(TICKET)
    assert etapas(tr) == [("ticket_recebido", "orquestrador"), ("classificacao", "classificador"),
                          ("subagente", "subagente:entrega"), ("composicao", "compositor"),
                          ("status_final", "orquestrador")]
    assert len({e.execucao for e in tr.all}) == 1 and all(e.ticket_id == "T1" for e in tr.all)


def test_evento_da_classificacao_mostra_o_tool_use_original_como_origem_da_rota():
    tr = InMemoryTrace()
    out = sistema([rota("entrega", conf=0.83)], [parecer()], [final()], trace=tr)[0].run(TICKET)
    e = por_etapa(tr, "classificacao")[0]
    assert e.tool_calls == out.classificacao.tool_calls and e.tool_calls[0].name == "entrega"
    assert e.tool_calls[0].arguments["confianca"] == 0.83
    assert e.entrada_projetada == {"texto": TICKET.texto, "produto": TICKET.produto}   # so a projecao
    assert e.decisao["areas"] == ["entrega"] and e.decisao["sem_rota"] is False


def test_evento_do_subagente_traz_chunks_com_id_score_e_conteudo_e_marca_os_citados():
    tr = InMemoryTrace()
    sistema([rota("entrega")], [parecer(fontes=("R1",))], [final()], trace=tr)[0].run(TICKET)
    e = por_etapa(tr, "subagente")[0]
    assert e.chunks and all(c.texto and 0 <= c.score <= 1 and c.id for c in e.chunks)
    assert {c.id for c in e.chunks if c.usado} == {"R1"}
    assert e.tool_calls[0].name == "emitir_parecer" and e.decisao["status_sugerido"] == "RESOLVIDO"
    assert "tipo_cliente" not in e.entrada_projetada and "vendedor" in e.entrada_projetada
    assert {g["tipo"] for g in e.gaps} >= {"incompleto"}


def test_status_final_do_trace_e_o_mesmo_do_estado_e_da_resposta():
    tr = InMemoryTrace()
    out = sistema([rota("entrega")], [parecer("AGUARDANDO_CLIENTE", acoes=["Envie o pedido"])],
                  [final(passos=["Envie o pedido"])], trace=tr)[0].run(TICKET)
    ultimo = tr.read("T1")[-1]
    assert ultimo.etapa == "status_final" and ultimo.status == out.state.status.value == out.resposta.status.value
    assert por_etapa(tr, "composicao")[0].status == "AGUARDANDO_CLIENTE"


def test_multiarea_registra_um_evento_por_subagente_na_ordem():
    tr = InMemoryTrace()
    sistema([rota("entrega", "defeito")], [parecer(), parecer("AGUARDANDO_CLIENTE", fontes=("R3",), acoes=["x"])],
            [final(passos=["x"], avisos=["a", "b"])], trace=tr)[0].run(TICKET)
    assert [e.agente for e in por_etapa(tr, "subagente")] == ["subagente:entrega", "subagente:defeito"]


def test_sem_rota_fica_registrado_com_a_mensagem_do_modelo_e_sem_eventos_de_subagente():
    tr = InMemoryTrace()
    sistema([LLMResponse(text="Qual produto?")], [],
            [final(status="AGUARDANDO_CLIENTE", passos=["Informe o produto"], avisos=[])], trace=tr)[0].run(TICKET)
    e = por_etapa(tr, "classificacao")[0]
    assert e.decisao["sem_rota"] is True and e.decisao["mensagem_modelo"] == "Qual produto?"
    assert por_etapa(tr, "subagente") == []


def test_classificacao_invalida_registra_erro_e_o_tool_use_original_que_causou_a_falha():
    tr = InMemoryTrace()
    _sistema_com(ScriptedLLM(rota("promocao")), ScriptedLLM(),
                 ScriptedLLM(final(passos=["Tente novamente"], avisos=["a"])), trace=tr).run(TICKET)
    e = por_etapa(tr, "classificacao")[0]
    assert e.erros and e.tool_calls[0].name == "promocao"
    assert tr.read("T1")[-1].status == "ERRO"


def test_llm_fora_do_ar_registra_erro_em_cada_etapa_afetada():
    tr = InMemoryTrace()
    _sistema_com(LLMQuebrado(), ScriptedLLM(), LLMQuebrado(), trace=tr).run(TICKET)
    assert por_etapa(tr, "classificacao")[0].erros and "fora do ar" in por_etapa(tr, "classificacao")[0].erros[0]
    assert por_etapa(tr, "composicao")[0].erros
    assert tr.read("T1")[-1].etapa == "status_final" and tr.read("T1")[-1].status == "ERRO"


def test_falha_do_compositor_apos_pareceres_validos_e_registrada():
    tr = InMemoryTrace()
    _sistema_com(ScriptedLLM(rota("entrega")), ScriptedLLM(parecer()), LLMQuebrado(), trace=tr).run(TICKET)
    assert por_etapa(tr, "subagente") and por_etapa(tr, "composicao")[0].erros
    assert tr.read("T1")[-1].status == "ERRO"


def test_falha_ao_gravar_o_trace_nao_e_engolida():
    class TraceQuebrado(InMemoryTrace):
        def record(self, event):
            raise TraceError("disco cheio")
    with pytest.raises(TraceError, match="disco cheio"):
        sistema([rota("entrega")], [parecer()], [final()], trace=TraceQuebrado())[0].run(TICKET)


def test_trace_permite_reconstruir_rota_evidencias_e_status_sem_olhar_o_resultado():
    tr = InMemoryTrace()
    sistema([rota("entrega", conf=0.9)], [parecer(fontes=("R1",))], [final()], trace=tr)[0].run(TICKET)
    ev = tr.read("T1")
    rota_escolhida = next(e for e in ev if e.etapa == "classificacao").tool_calls[0].name
    usados = [c.id for e in ev if e.etapa == "subagente" for c in e.chunks if c.usado]
    status = ev[-1].status
    assert (rota_escolhida, usados, status) == ("entrega", ["R1"], "RESOLVIDO")
    assert Area(rota_escolhida) is Area.ENTREGA


def test_fluxo_completo_grava_jsonl_valido_em_disco_e_nunca_a_chave_de_api(tmp_path, monkeypatch):
    import json

    from src.adapters.jsonl_trace import JsonlTrace
    monkeypatch.setenv("OPENAI_API_KEY", "SEGREDO-NAO-VAZAR-123")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "SEGREDO-NAO-VAZAR-456")
    tr = JsonlTrace(tmp_path / "traces")
    out = sistema([rota("entrega")], [parecer()], [final()], trace=tr)[0].run(TICKET)
    arquivo = tmp_path / "traces" / "T1.jsonl"
    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["etapa"] for x in linhas] == [
        "ticket_recebido", "classificacao", "subagente", "composicao", "status_final"]
    assert "SEGREDO-NAO-VAZAR" not in arquivo.read_text(encoding="utf-8")
    assert tr.read("T1")[-1].status == out.state.status.value


def test_saida_rejeitada_do_compositor_fica_no_trace_para_auditoria():
    tr = InMemoryTrace()
    ruim = final(proximos_passos="texto solto em vez de lista")
    _sistema_com(ScriptedLLM(rota("entrega")), ScriptedLLM(parecer()), ScriptedLLM(ruim), trace=tr).run(TICKET)
    e = por_etapa(tr, "composicao")[0]
    assert e.erros and e.tool_calls[0].name == "responder_cliente"
    assert e.tool_calls[0].arguments["proximos_passos"] == "texto solto em vez de lista"
