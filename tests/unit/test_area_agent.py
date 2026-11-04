import json

from src.application.area_agent import AreaAgent
from src.application.area_prompts import AREA_PROMPTS
from src.domain.area import Area
from src.domain.coherence import GAP_BASE_SEM_POLITICA
from src.domain.models import Chamado, Ticket
from src.domain.policy import Limiares
from src.domain.status import TicketStatus as S
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, tool_call
from tests.fakes.retriever import InMemoryRetriever

LIMIARES_BAIXOS = Limiares(recuperacao_minima=0.05, confianca_minima=0.5)  # fake usa Jaccard (escala menor)


def chamado(i, texto, classe="entrega"):
    return Chamado(id=f"R{i}", linha_csv=i + 1, texto=texto, produto="Mouse", categoria_produto="game",
                   vendedor="V", tipo_vendedor="vendedor", tipo_cliente="padrao",
                   classe=classe, categoria_informada=classe)


BASE = [chamado(1, "pedido atrasado e o rastreio parou sem atualizar"),
        chamado(2, "a transportadora nao entregou o pedido no endereco"),
        chamado(3, "produto chegou quebrado e nao liga", "divergente_defeito")]

TICKET = Ticket(id="T1", texto="meu pedido atrasado o rastreio parou", produto="Mouse", tipo_cliente="premium",
                vendedor="Loja X", tipo_vendedor="vendedor")


def parecer_call(**over):
    args = dict(conclusao="Caso de atraso; faltam dados.", status_sugerido="AGUARDANDO_CLIENTE",
                acoes_cliente=["Envie o numero do pedido"], fontes_citadas=["R1"], dados_faltantes=[])
    args.update(over)
    return LLMResponse(tool_calls=[tool_call("emitir_parecer", **args)], raw={"fake": True})


def agente(llm, area=Area.ENTREGA):
    r = InMemoryRetriever()
    r.index(BASE)
    return AreaAgent(area, llm, r, k=3, limiares=LIMIARES_BAIXOS)


def test_caminho_feliz_gera_parecer_fundamentado_nas_fontes_citadas():
    llm = ScriptedLLM(parecer_call())
    res = agente(llm).run(TICKET)
    p = res.parecer
    assert (p.area, p.status_sugerido) is not None and p.area is Area.ENTREGA
    assert p.status_sugerido is S.AGUARDANDO_CLIENTE and p.acoes_cliente == ["Envie o numero do pedido"]
    assert [e.chunk_id for e in p.evidencias] == ["R1"]          # so o que o modelo citou
    assert p.evidencias[0].fonte == "chamados-200.csv:R1 (linha 2)"
    assert GAP_BASE_SEM_POLITICA in p.gaps
    assert len(res.recuperados) >= 1 and res.tool_calls[0].name == "emitir_parecer" and res.raw == {"fake": True}


def test_modelo_recebe_prompt_da_area_tool_forcada_e_conteudo_recuperado_como_dado():
    llm = ScriptedLLM(parecer_call())
    agente(llm).run(TICKET)
    c = llm.calls[0]
    assert c["system"] == AREA_PROMPTS[Area.ENTREGA]
    assert c["tool_choice"] == "emitir_parecer" and [t.name for t in c["tools"]] == ["emitir_parecer"]
    assert "<casos_anteriores>" in c["user"] and "R1" in c["user"]
    assert "pedido atrasado e o rastreio parou sem atualizar" in c["user"]   # conteudo, nao so ids
    assert "<ticket_data>" in c["user"] and "<lacunas_detectadas>" in c["user"]


def test_agente_recebe_somente_a_projecao_da_sua_area():
    llm = ScriptedLLM(parecer_call())
    agente(llm, Area.ENTREGA).run(TICKET)
    user = llm.calls[0]["user"]
    assert "Loja X" in user and "Mouse" in user
    assert "premium" not in user and "tipo_cliente" not in user  # so a area de devolucao recebe isso


def test_cada_area_usa_seu_proprio_prompt_de_sistema():
    for area in Area:
        llm = ScriptedLLM(parecer_call())
        agente(llm, area).run(TICKET)
        assert llm.calls[0]["system"] == AREA_PROMPTS[area]


def test_resultado_e_serializavel_para_o_trace():
    res = agente(ScriptedLLM(parecer_call())).run(TICKET)
    json.dumps(res.model_dump(mode="json"), ensure_ascii=False)


# ---------- ciclo 5: lacunas e coerencia ----------
from src.domain.models import GapType  # noqa: E402


def agente_padrao(llm, area=Area.ENTREGA):
    """Com limiares do dominio (Jaccard do fake cai abaixo de 0.35 para textos distintos)."""
    r = InMemoryRetriever()
    r.index(BASE)
    return AreaAgent(area, llm, r, k=3)


def tipos(p):
    return [g.tipo for g in p.gaps]


def test_recuperacao_fraca_vira_lacuna_no_parecer_e_o_modelo_e_avisado():
    t = Ticket(id="T9", texto="quero saber como alterar a forma de pagamento do meu cartao", produto="Mouse")
    llm = ScriptedLLM(parecer_call(status_sugerido="ESCALADO_HUMANO", acoes_cliente=[], fontes_citadas=[]))
    res = agente_padrao(llm).run(t)
    assert GapType.RECUPERACAO_FRACA in tipos(res.parecer)
    assert "recuperacao_fraca" in llm.calls[0]["user"]


def test_resolvido_com_lacuna_bloqueante_nao_passa_vira_erro_explicito_e_registrado():
    t = Ticket(id="T9", texto="quero saber como alterar a forma de pagamento do meu cartao", produto="Mouse")
    llm = ScriptedLLM(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], fontes_citadas=["R1"]))
    p = agente_padrao(llm).run(t).parecer
    assert p.status_sugerido is S.ERRO
    erro = [g for g in p.gaps if g.tipo is GapType.ERRO]
    assert erro and "RESOLVIDO" in erro[0].descricao
    assert GapType.RECUPERACAO_FRACA in tipos(p)      # a lacuna original nao some


def test_dados_faltantes_informados_pelo_modelo_viram_lacuna_ausente_e_bloqueiam_resolvido():
    llm = ScriptedLLM(parecer_call(status_sugerido="AGUARDANDO_CLIENTE", dados_faltantes=["numero do pedido"]))
    p = agente(llm).run(TICKET).parecer
    ausente = [g for g in p.gaps if g.tipo is GapType.AUSENTE]
    assert ausente and "numero do pedido" in ausente[0].descricao

    llm = ScriptedLLM(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], dados_faltantes=["numero do pedido"]))
    assert agente(llm).run(TICKET).parecer.status_sugerido is S.ERRO


def test_conflito_entre_categoria_do_cliente_e_area_vira_lacuna_conflitante():
    t = TICKET.model_copy(update={"categoria_informada": "devolucao_ressarcimento"})
    p = agente(ScriptedLLM(parecer_call())).run(t).parecer
    assert GapType.CONFLITANTE in tipos(p)


def test_aguardando_cliente_sem_acao_para_o_cliente_e_incoerente():
    p = agente(ScriptedLLM(parecer_call(acoes_cliente=[]))).run(TICKET).parecer
    assert p.status_sugerido is S.ERRO and any("acao" in g.descricao for g in p.gaps if g.tipo is GapType.ERRO)


# ---------- ciclo 6: falhas viram parecer ERRO explicito (nunca excecao, nunca silencio) ----------
import pytest  # noqa: E402

from src.domain.errors import LLMError, RetrievalError  # noqa: E402


class RetrieverQuebrado:
    def index(self, chamados): ...

    def search(self, *a, **k):
        raise RetrievalError("indice corrompido")


class LLMQuebrado:
    def chat(self, *a, **k):
        raise LLMError("timeout")


def _erro(p):
    return [g for g in p.gaps if g.tipo is GapType.ERRO]


def test_falha_do_rag_nao_chama_o_llm_e_registra_erro():
    llm = ScriptedLLM()
    res = AreaAgent(Area.ENTREGA, llm, RetrieverQuebrado()).run(TICKET)
    assert res.parecer.status_sugerido is S.ERRO and llm.calls == []
    assert "indice corrompido" in _erro(res.parecer)[0].descricao and res.recuperados == []


def test_falha_do_llm_registra_erro_e_preserva_o_que_o_rag_trouxe():
    r = InMemoryRetriever()
    r.index(BASE)
    res = AreaAgent(Area.ENTREGA, LLMQuebrado(), r, limiares=LIMIARES_BAIXOS).run(TICKET)
    assert res.parecer.status_sugerido is S.ERRO and "timeout" in _erro(res.parecer)[0].descricao
    assert res.recuperados  # o trace ainda mostra os trechos recuperados


@pytest.mark.parametrize("resp,trecho", [
    (LLMResponse(text="nao vou chamar a tool"), "emitir_parecer"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", id="a", conclusao="c", status_sugerido="RESOLVIDO",
                                       fontes_citadas=["R1"]),
                             tool_call("emitir_parecer", id="b", conclusao="c", status_sugerido="IMPOSSIVEL",
                                       fontes_citadas=[])]), "exatamente uma"),
    (LLMResponse(tool_calls=[tool_call("outra_tool", conclusao="c")]), "emitir_parecer"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", status_sugerido="IMPOSSIVEL", fontes_citadas=[])]),
     "conclusao"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="c", status_sugerido="TALVEZ",
                                       fontes_citadas=[])]), "status"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="c", status_sugerido="EM_ANALISE",
                                       fontes_citadas=[])]), "status"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="c", status_sugerido="IMPOSSIVEL",
                                       fontes_citadas=["R999"])]), "R999"),
    (LLMResponse(tool_calls=[tool_call("emitir_parecer", conclusao="c", status_sugerido="IMPOSSIVEL",
                                       fontes_citadas="R1")]), "fontes_citadas"),
])
def test_saida_invalida_do_modelo_vira_parecer_erro_com_a_causa(resp, trecho):
    res = agente(ScriptedLLM(resp)).run(TICKET)
    assert res.parecer.status_sugerido is S.ERRO
    assert trecho in _erro(res.parecer)[0].descricao
    assert res.tool_calls == resp.tool_calls   # tool_use original preservado no resultado


# ---------- ciclo 7: excluir_ids, isolamento entre chamados, fabrica ----------
from src.application.area_agent import build_area_agents  # noqa: E402


def test_excluir_ids_chega_ao_retriever_e_o_proprio_registro_nao_aparece():
    llm = ScriptedLLM(parecer_call(fontes_citadas=[]))
    res = agente(llm).run(TICKET.model_copy(update={"texto": BASE[0].texto}), excluir_ids=frozenset({"R1"}))
    assert "R1" not in {e.chunk_id for e in res.recuperados}
    assert '"id": "R1"' not in llm.calls[0]["user"]


def test_nenhum_estado_vaza_de_um_chamado_para_o_seguinte():
    llm = ScriptedLLM(parecer_call(), parecer_call())
    ag = agente(llm)
    ag.run(Ticket(id="A", texto="SEGREDO-DO-CHAMADO-A pedido atrasado", produto="Mouse"))
    ag.run(Ticket(id="B", texto="pedido atrasado rastreio parou", produto="Mouse"))
    assert "SEGREDO-DO-CHAMADO-A" not in llm.calls[1]["user"]


def test_fabrica_cria_cinco_agentes_distintos_um_por_area():
    r = InMemoryRetriever()
    r.index(BASE)
    agentes = build_area_agents(ScriptedLLM(), r)
    assert set(agentes) == set(Area) and all(a.area is area for area, a in agentes.items())
    assert len({id(a) for a in agentes.values()}) == 5


def test_status_sugerido_vem_primeiro_no_esquema_do_parecer():
    # campo decisivo antes do texto longo: o modelo nao o esquece depois de redigir a conclusao
    from src.application.area_agent import PARECER_TOOL
    assert next(iter(PARECER_TOOL.parameters["properties"])) == "status_sugerido"
