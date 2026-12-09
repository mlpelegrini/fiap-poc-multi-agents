import json

import pytest

from src.application.area_agent import AreaAgent
from src.application.area_prompts import AREA_PROMPTS
from src.domain.area import Area
from src.domain.coherence import GAP_SEM_REGRA_APLICADA
from src.domain.models import Chamado, Ticket
from src.domain.policy import Limiares
from src.domain.status import TicketStatus as S
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, SempreResponde, tool_call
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
    assert GAP_SEM_REGRA_APLICADA in p.gaps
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
    assert "tipo_vendedor" not in user and "categoria_informada" not in user   # fora do recorte de entrega
    assert "premium" in user   # o plano vai a toda area: regras do Clube Q+ (fila, teto, prazos) valem em todas


def test_cada_area_usa_seu_proprio_prompt_de_sistema():
    for area in Area:
        llm = ScriptedLLM(parecer_call(fontes_citadas=[]))     # cada area recupera so os casos dela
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
    llm = SempreResponde(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], fontes_citadas=["R1"]))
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

    llm = SempreResponde(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], dados_faltantes=["numero do pedido"]))
    assert agente(llm).run(TICKET).parecer.status_sugerido is S.ERRO


def test_categoria_informada_nao_e_verificada_por_area_e_sim_no_roteamento():
    # a comparacao com a categoria do cliente e feita uma vez, contra toda a rota (ProcessTicket)
    t = TICKET.model_copy(update={"categoria_informada": "devolucao_ressarcimento"})
    p = agente(ScriptedLLM(parecer_call())).run(t).parecer
    assert GapType.CONFLITANTE not in tipos(p)


class RetrieverEspiao(InMemoryRetriever):
    def __init__(self):
        super().__init__()
        self.buscas = []

    def search(self, query, k=5, classes=None, excluir_ids=frozenset()):
        self.buscas.append(classes)
        return super().search(query, k=k, classes=classes, excluir_ids=excluir_ids)


@pytest.mark.parametrize("area,classes", [(Area.ENTREGA, {"entrega"}), (Area.DEFEITO, {"divergente_defeito"}),
                                          (Area.DIVERGENTE, {"divergente_defeito"})])
def test_cada_subagente_consulta_so_os_casos_da_sua_area(area, classes):
    r = RetrieverEspiao()
    r.index(BASE)
    res = AreaAgent(area, ScriptedLLM(parecer_call(fontes_citadas=[])), r, k=3, limiares=LIMIARES_BAIXOS).run(TICKET)
    assert r.buscas == [frozenset(classes)]
    assert res.recuperados and all(e.classe in classes for e in res.recuperados)


def test_aguardando_cliente_sem_acao_para_o_cliente_e_incoerente():
    p = agente(SempreResponde(parecer_call(acoes_cliente=[]))).run(TICKET).parecer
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
    res = agente(SempreResponde(resp)).run(TICKET)
    assert res.parecer.status_sugerido is S.ERRO
    assert trecho in _erro(res.parecer)[0].descricao
    assert res.tool_calls == resp.tool_calls * 2   # tool_use original das duas tentativas preservado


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


# ---------- uma re-tentativa com feedback da validacao (nunca conserto silencioso) ----------
def test_parecer_incoerente_ganha_uma_nova_tentativa_com_o_motivo_e_ambas_ficam_registradas():
    ruim = parecer_call(acoes_cliente=[])                      # AGUARDANDO_CLIENTE sem acao: incoerente
    boa = parecer_call(acoes_cliente=["Envie o numero do pedido"])
    llm = ScriptedLLM(ruim, boa)
    res = agente(llm).run(TICKET)
    assert res.parecer.status_sugerido is S.AGUARDANDO_CLIENTE and res.parecer.acoes_cliente
    assert len(llm.calls) == 2
    assert "acao" in llm.calls[1]["user"] and "acao" not in llm.calls[0]["user"]   # o motivo chega so na 2a
    assert len(res.tentativas_invalidas) == 1 and "acao" in res.tentativas_invalidas[0]
    assert len(res.tool_calls) == 2                                              # a recusada continua no trace
    assert not [g for g in res.parecer.gaps if g.tipo is GapType.ERRO]


def test_saida_fora_do_contrato_tambem_ganha_uma_nova_tentativa():
    llm = ScriptedLLM(LLMResponse(text="nao vou chamar a tool"), parecer_call())
    res = agente(llm).run(TICKET)
    assert res.parecer.status_sugerido is S.AGUARDANDO_CLIENTE and len(llm.calls) == 2
    assert "emitir_parecer" in res.tentativas_invalidas[0]


def test_o_retry_e_um_so_e_o_erro_da_segunda_tentativa_e_o_que_fica():
    llm = SempreResponde(parecer_call(acoes_cliente=[]))
    res = agente(llm).run(TICKET)
    assert len(llm.calls) == 2 and res.parecer.status_sugerido is S.ERRO
    assert len(res.tentativas_invalidas) == 1


def test_falha_de_infraestrutura_do_llm_nao_e_repetida():
    class Conta:
        n = 0

        def chat(self, *a, **k):
            Conta.n += 1
            raise LLMError("timeout")
    r = InMemoryRetriever()
    r.index(BASE)
    AreaAgent(Area.ENTREGA, Conta(), r, limiares=LIMIARES_BAIXOS).run(TICKET)
    assert Conta.n == 1


def test_primeira_tentativa_boa_nao_gera_tentativas_invalidas_nem_feedback():
    llm = ScriptedLLM(parecer_call())
    res = agente(llm).run(TICKET)
    assert res.tentativas_invalidas == [] and len(llm.calls) == 1


def test_resolvido_sem_fonte_citada_vira_nova_tentativa_e_depois_erro_explicito_sem_excecao():
    # antes: Parecer(RESOLVIDO, sem base) levantava ValidationError sem tratamento
    llm = SempreResponde(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], fontes_citadas=[]))
    res = agente(llm).run(TICKET)
    assert len(llm.calls) == 2 and res.parecer.status_sugerido is S.ERRO
    assert any("regra" in g.descricao for g in res.parecer.gaps if g.tipo is GapType.ERRO)


def test_consulta_a_base_usa_so_o_relato_do_cliente():
    from src.application.area_agent import consulta_do_ticket
    assert consulta_do_ticket(TICKET) == TICKET.texto and "Mouse" not in consulta_do_ticket(TICKET)



# ---------- politica da area ----------
from src.application.area_prompts import AREA_PROMPTS_COM_POLITICA  # noqa: E402
from tests.fakes.politicas import CITACAO, POLITICA_TESTE, REGRA, PoliticaFixa  # noqa: E402


def agente_pol(llm, area=Area.ENTREGA, politicas=None):
    r = InMemoryRetriever()
    r.index(BASE)
    return AreaAgent(area, llm, r, k=3, limiares=LIMIARES_BAIXOS, politicas=politicas or PoliticaFixa())


def resolvido(**over):
    args = dict(status_sugerido="RESOLVIDO", acoes_cliente=[], fontes_citadas=[],
                regras_aplicadas=[CITACAO], conclusao="Atraso confirmado: reenvio ou reembolso.")
    args.update(over)
    return parecer_call(**args)


def test_com_politica_o_subagente_recebe_as_regras_da_area_como_dado_e_o_campo_para_cita_las():
    llm = ScriptedLLM(parecer_call())
    agente_pol(llm).run(TICKET)
    c = llm.calls[0]
    assert c["system"] == AREA_PROMPTS_COM_POLITICA[Area.ENTREGA]
    assert "<politica_da_area>" in c["user"] and REGRA.id in c["user"] and REGRA.texto in c["user"]
    assert "regras_aplicadas" in c["tools"][0].parameters["properties"]


def test_sem_politica_nao_ha_bloco_nem_campo_de_regras():
    llm = ScriptedLLM(parecer_call())
    agente(llm).run(TICKET)
    assert "<politica_da_area>" not in llm.calls[0]["user"]
    assert "regras_aplicadas" not in llm.calls[0]["tools"][0].parameters["properties"]


def test_resolvido_com_regra_aplicada_e_aceito_sem_caso_citado_e_sem_a_lacuna_de_falta_de_regra():
    res = agente_pol(ScriptedLLM(resolvido())).run(TICKET)
    p = res.parecer
    assert p.status_sugerido is S.RESOLVIDO and [r.regra for r in p.regras_aplicadas] == [REGRA]
    assert p.regras_aplicadas[0].como_se_aplica == CITACAO["como_se_aplica"]
    assert GAP_SEM_REGRA_APLICADA not in p.gaps


def test_parecer_sem_regra_aplicada_carrega_a_lacuna_de_falta_de_regra():
    p = agente_pol(ScriptedLLM(parecer_call())).run(TICKET).parecer
    assert GAP_SEM_REGRA_APLICADA in p.gaps


def test_regra_citada_que_nao_esta_na_politica_e_saida_invalida_com_nova_tentativa():
    llm = ScriptedLLM(resolvido(regras_aplicadas=[{"id": "POL-INVENTADA-09", "como_se_aplica": "porque sim, aplica-se"}]),
                      resolvido())
    res = agente_pol(llm).run(TICKET)
    assert len(llm.calls) == 2 and "POL-INVENTADA-09" in res.tentativas_invalidas[0]
    assert res.parecer.status_sugerido is S.RESOLVIDO


def test_prazo_que_nao_esta_na_politica_nem_no_chamado_e_recusado_com_o_motivo():
    inventado = resolvido(conclusao="Voce recebe o reembolso em 15 dias uteis.")
    llm = ScriptedLLM(inventado, resolvido(conclusao="Voce escolhe entre reenvio e reembolso em ate 7 dias."))
    res = agente_pol(llm).run(TICKET)
    assert len(llm.calls) == 2 and "15" in llm.calls[1]["user"]
    assert res.parecer.status_sugerido is S.RESOLVIDO and "7 dias" in res.parecer.conclusao


def test_prazo_da_politica_da_area_e_aceito_mesmo_sem_a_regra_citada():
    # Medido (avaliacao real): o modelo cita o prazo de uma regra ao pedir um dado ("a data de recebimento
    # define o prazo de 7 dias") ou ao dizer que ela NAO se aplica, sem cita-la como aplicada. O numero esta
    # na politica entregue a ele: nao e inventado.
    llm = ScriptedLLM(parecer_call(acoes_cliente=["Informe a data de recebimento: ela define o prazo de 7 dias."]))
    res = agente_pol(llm).run(TICKET)
    assert len(llm.calls) == 1 and res.parecer.status_sugerido is S.AGUARDANDO_CLIENTE


def test_prazo_inventado_nas_acoes_persistente_vira_erro_explicito():
    llm = SempreResponde(parecer_call(acoes_cliente=["Envie as fotos em 3 dias"]))
    p = agente_pol(llm).run(TICKET).parecer
    assert p.status_sugerido is S.ERRO and any("3" in g.descricao for g in p.gaps if g.tipo is GapType.ERRO)


def test_fabrica_entrega_a_cada_agente_a_mesma_porta_de_politicas():
    ags = build_area_agents(ScriptedLLM(), InMemoryRetriever(), politicas=POLITICA_TESTE)
    assert all(ags[a]._politicas is POLITICA_TESTE for a in Area)


def test_politica_e_consultada_pela_area_do_subagente_e_pela_data_de_abertura_do_chamado():
    pol = PoliticaFixa()
    t = TICKET.model_copy(update={"data_abertura": "2026-05-15"})
    res = agente_pol(ScriptedLLM(parecer_call(fontes_citadas=[])), area=Area.DEFEITO, politicas=pol).run(t)
    assert pol.consultas == [(Area.DEFEITO, "2026-05-15")]
    assert res.data_referencia == "2026-05-15" and res.trechos_politica == [REGRA]


def test_sem_data_de_abertura_vale_a_politica_de_hoje():
    from datetime import date
    pol = PoliticaFixa()
    agente_pol(ScriptedLLM(parecer_call()), politicas=pol).run(TICKET)
    assert pol.consultas[0][1] == date.today().isoformat()


def test_o_modelo_ve_a_data_de_vigencia_e_os_dados_que_escolhem_a_regra():
    llm = ScriptedLLM(parecer_call())
    t = TICKET.model_copy(update={"data_abertura": "2026-07-26", "valor_pago": "R$ 81,53",
                                  "categoria_produto": "brinquedo", "tipo_cliente": "premium"})
    agente_pol(llm).run(t)
    u = llm.calls[0]["user"]
    assert '"vigente_em": "2026-07-26"' in u and "R$ 81,53" in u and "brinquedo" in u and "premium" in u


def test_prazo_de_trecho_vigente_nao_recuperado_tambem_e_fundamento():
    # o modelo pode citar o prazo de outra clausula vigente da area (ex.: ao pedir um dado); nao e inventado
    outra = REGRA.model_copy(update={"id": "pol-teste-01#2-1", "texto": "A analise termina em 10 dias uteis."})

    class SoRecupera1(PoliticaFixa):
        def vigentes(self, area, data):
            return [REGRA, outra]
    llm = ScriptedLLM(parecer_call(acoes_cliente=["Envie as fotos; a analise leva 10 dias uteis."]))
    res = agente_pol(llm, politicas=SoRecupera1([REGRA])).run(TICKET)
    assert len(llm.calls) == 1 and res.parecer.status_sugerido is S.AGUARDANDO_CLIENTE


def test_area_sem_trecho_vigente_trabalha_sem_politica_e_declara_a_lacuna():
    llm = ScriptedLLM(parecer_call())
    p = agente_pol(llm, politicas=PoliticaFixa([])).run(TICKET).parecer
    assert "<politica_da_area>" not in llm.calls[0]["user"] and GAP_SEM_REGRA_APLICADA in p.gaps


def test_falha_na_busca_da_politica_vira_erro_explicito():
    from src.domain.errors import RetrievalError

    class Quebrada(PoliticaFixa):
        def buscar(self, *a, **k):
            raise RetrievalError("indice de politicas indisponivel")
    llm = ScriptedLLM()
    p = agente_pol(llm, politicas=Quebrada()).run(TICKET).parecer
    assert p.status_sugerido is S.ERRO and llm.calls == []
    assert any("politicas" in g.descricao for g in p.gaps if g.tipo is GapType.ERRO)



@pytest.mark.parametrize("citacao,trecho", [
    ([{"id": REGRA.id, "como_se_aplica": "  "}], "como_se_aplica"),                # sem justificativa
    ([{"id": REGRA.id}], "como_se_aplica"),
    ([REGRA.id], "regras_aplicadas"),                                                # formato antigo: so o id
    ([CITACAO, CITACAO], "repetida"),
])
def test_citacao_de_regra_sem_justificativa_ou_fora_do_formato_e_saida_invalida_com_nova_tentativa(citacao, trecho):
    llm = ScriptedLLM(resolvido(regras_aplicadas=citacao), resolvido())
    res = agente_pol(llm).run(TICKET)
    assert len(llm.calls) == 2 and trecho in res.tentativas_invalidas[0]
    assert res.parecer.status_sugerido is S.RESOLVIDO


def test_tool_pede_o_id_e_como_a_regra_se_aplica():
    from src.application.area_agent import parecer_tool
    item = parecer_tool(False, com_politica=True).parameters["properties"]["regras_aplicadas"]["items"]
    assert item["type"] == "object" and set(item["required"]) == {"id", "como_se_aplica"}


def test_id_da_regra_e_restrito_aos_trechos_recuperados_no_esquema_da_tool():
    # caso real (gate, AV-03): o modelo citava regras existentes na central, mas fora dos trechos que recebeu
    llm = ScriptedLLM(resolvido())
    agente_pol(llm).run(TICKET)
    item = llm.calls[0]["tools"][0].parameters["properties"]["regras_aplicadas"]["items"]
    assert item["properties"]["id"]["enum"] == [REGRA.id]


def test_regra_fora_dos_trechos_recebidos_gera_feedback_com_os_ids_validos():
    fora = {"id": "pol-teste-01#9-9-outra-secao", "como_se_aplica": "regra de outro trecho"}
    llm = ScriptedLLM(resolvido(regras_aplicadas=[fora]), resolvido())
    res = agente_pol(llm).run(TICKET)
    fb = llm.calls[1]["user"]
    assert fora["id"] in fb and f"ids validos: {[REGRA.id]}" in fb
    assert res.parecer.status_sugerido is S.RESOLVIDO


def test_chamados_simultaneos_no_mesmo_subagente_nao_misturam_os_trechos_de_politica():
    # caso real (gate, AV-03): a avaliacao roda chamados em paralelo com as mesmas instancias; os trechos ficavam
    # no objeto e um chamado era validado contra a politica recuperada para outro
    from src.domain.politica import RegraPolitica

    outra = RegraPolitica(id="pol-teste-02#2-1-outra", documento="pol-teste-02", titulo="Secao 2", texto="Outra.")

    class PorChamado(PoliticaFixa):
        def buscar(self, consulta, area, data_referencia, k):
            return [REGRA] if consulta == TICKET.texto else [outra]

    segundo = TICKET.model_copy(update={"id": "T2", "texto": TICKET.texto + " de novo"})
    agente: AreaAgent

    def primeiro_chamado(tools):  # enquanto o 1o espera o modelo, o 2o roda inteiro no mesmo agente
        agente.run(segundo)
        return resolvido()

    def segundo_chamado(tools):
        return resolvido(regras_aplicadas=[{"id": outra.id, "como_se_aplica": "efeito no segundo caso"}])

    agente = agente_pol(ScriptedLLM(primeiro_chamado, segundo_chamado), politicas=PorChamado())
    res = agente.run(TICKET)
    assert res.parecer.status_sugerido is S.RESOLVIDO and res.tentativas_invalidas == []
    assert [r.id for r in res.trechos_politica] == [REGRA.id]


def test_feedback_de_trecho_repetido_nomeia_o_trecho_e_diz_como_corrigir():
    llm = ScriptedLLM(resolvido(regras_aplicadas=[CITACAO, {**CITACAO, "como_se_aplica": "outro efeito do trecho"}]),
                      resolvido())
    res = agente_pol(llm).run(TICKET)
    fb = llm.calls[1]["user"]
    assert REGRA.id in fb and "uma unica vez" in fb and res.parecer.status_sugerido is S.RESOLVIDO
