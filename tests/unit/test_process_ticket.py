import json

from src.application.area_agent import build_area_agents
from src.application.classifier import Classifier
from src.application.composer import Composer
from src.application.process_ticket import ProcessTicket
from src.domain.area import Area
from src.domain.models import Chamado, Ticket
from src.domain.policy import Limiares
from src.domain.resposta import Desfecho
from src.domain.status import TicketStatus as S
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, tool_call, responde_cliente
from tests.fakes.retriever import InMemoryRetriever
from tests.fakes.trace import InMemoryTrace
from tests.fakes.politicas import CITACAO, POLITICA_TESTE, REGRA

LIMIARES_BAIXOS = Limiares(recuperacao_minima=0.05, confianca_minima=0.5)


def chamado(i, texto, classe):
    return Chamado(id=f"R{i}", linha_csv=i + 1, texto=texto, produto="Mouse", categoria_produto="game",
                   vendedor="V", tipo_vendedor="vendedor", tipo_cliente="padrao",
                   classe=classe, categoria_informada=classe)


BASE = [chamado(1, "pedido atrasado e o rastreio parou sem atualizar", "entrega"),
        chamado(2, "a transportadora nao entregou o pedido no endereco", "entrega"),
        chamado(3, "produto chegou quebrado e nao liga", "divergente_defeito"),
        chamado(4, "produto quebrado veio com defeito e nao funciona", "divergente_defeito")]
TICKET = Ticket(id="T1", texto="pedido atrasado e o rastreio parou sem atualizar", produto="Mouse",
                tipo_cliente="premium", vendedor="Loja X", tipo_vendedor="vendedor")


def rota(*areas, conf=0.9, escalar=False):
    return LLMResponse(tool_calls=[tool_call(a, id=f"c{i}", confianca=conf, justificativa="j", precisa_escalar=escalar)
                                   for i, a in enumerate(areas)], raw={"cls": 1})


def parecer(status="RESOLVIDO", fontes=("R1",), acoes=(), **kw):
    args = dict(conclusao="Analise concluida.", status_sugerido=status, acoes_cliente=list(acoes),
                fontes_citadas=list(fontes), dados_faltantes=[], regras_aplicadas=[CITACAO])
    args.update(kw)
    return LLMResponse(tool_calls=[tool_call("emitir_parecer", **args)], raw={"ag": 1})


def final(mensagem="Resolvemos o seu caso.", passos=("Nada mais a fazer",), avisos=("Baseado em casos parecidos.",), **kw):
    args = dict(mensagem=mensagem, proximos_passos=list(passos))
    args.update(kw)
    return responde_cliente(avisos, raw={"cp": 1}, **args)


def sistema(cls, ags, comp, base=BASE, trace=None):
    r = InMemoryRetriever()
    r.index(base)
    llm_c, llm_a, llm_f = ScriptedLLM(*cls), ScriptedLLM(*ags), ScriptedLLM(*comp)
    pt = ProcessTicket(Classifier(llm_c), build_area_agents(llm_a, r, k=3, limiares=LIMIARES_BAIXOS, politicas=POLITICA_TESTE), Composer(llm_f),
                       trace or InMemoryTrace(), retriever=r, k=3)
    return pt, llm_c, llm_a, llm_f


# ---------- ciclo 5: caminho feliz ----------
def test_chamado_percorre_classificador_subagente_e_compositor_sem_intervencao():
    pt, llm_c, llm_a, llm_f = sistema([rota("entrega")], [parecer()], [final()])
    out = pt.run(TICKET)
    assert out.state.status is S.RESOLVIDO and out.resposta.status is S.RESOLVIDO
    assert out.resposta.desfecho is Desfecho.SOLUCAO and out.resposta.mensagem == "Resolvemos o seu caso."
    assert out.classificacao.tool_calls[0].name == "entrega"           # rota veio do tool_use do modelo
    assert list(out.agentes) == [Area.ENTREGA] and out.agentes[Area.ENTREGA].recuperados
    assert out.composicao.raw == {"cp": 1} and out.resposta.fontes == ["chamados-200.csv:R1 (linha 2)", REGRA.fonte]
    assert len(llm_c.calls) == len(llm_a.calls) == len(llm_f.calls) == 1


def test_status_da_resposta_reflete_o_estado_real_nao_um_valor_fixo():
    pt, *_ = sistema([rota("entrega")], [parecer("AGUARDANDO_CLIENTE", acoes=["Envie o pedido"])],
                     [final("Precisamos de dados.", passos=["Envie o pedido"])])
    out = pt.run(TICKET)
    assert out.state.status is S.AGUARDANDO_CLIENTE is out.resposta.status
    assert out.resposta.desfecho is Desfecho.INSTRUCOES


def test_excluir_ids_chega_aos_subagentes():
    # sem o proprio registro a recuperacao enfraquece: varias lacunas, que o compositor precisa explicar
    pt, _, llm_a, _ = sistema([rota("entrega")], [parecer(fontes=()), parecer(fontes=())],   # recusado e re-tentado
                              [final(avisos=["a", "b", "c", "d"])])
    out = pt.run(TICKET, excluir_ids=frozenset({"R1"}))
    assert out.state.status.is_final
    assert '"id": "R1"' not in llm_a.calls[0]["user"]


def test_estados_de_chamados_diferentes_sao_independentes():
    pt, *_ = sistema([rota("entrega"), rota("entrega")], [parecer(), parecer()], [final(), final()])
    a = pt.run(TICKET)
    b = pt.run(TICKET.model_copy(update={"id": "T2"}))
    assert a.state is not b.state and a.state.ticket.id == "T1" and b.state.ticket.id == "T2"
    assert len(a.state.pareceres) == len(b.state.pareceres) == 1


def test_outcome_e_serializavel_para_o_trace():
    pt, *_ = sistema([rota("entrega")], [parecer()], [final()])
    json.dumps(pt.run(TICKET).model_dump(mode="json"), ensure_ascii=False)


# ---------- ciclo 6: multiarea, sem rota, escalada, baixa confianca (tratados explicitamente) ----------
def test_multiarea_roda_um_subagente_por_area_e_o_pior_status_vence():
    pt, _, llm_a, llm_f = sistema(
        [rota("entrega", "defeito")],
        [parecer("RESOLVIDO"), parecer("AGUARDANDO_CLIENTE", fontes=("R3",), acoes=["Envie fotos do defeito"])],
        [final("Precisamos de fotos.", passos=["Envie fotos do defeito"], avisos=["a", "b"])])
    out = pt.run(TICKET)
    assert list(out.agentes) == [Area.ENTREGA, Area.DEFEITO] and len(llm_a.calls) == 2
    assert out.state.status is S.AGUARDANDO_CLIENTE is out.resposta.status
    assert "entrega" in llm_f.calls[0]["user"] and "defeito" in llm_f.calls[0]["user"]


def test_sem_rota_nao_aciona_subagentes_e_o_compositor_decide_entre_status_permitidos():
    pt, _, llm_a, _ = sistema(
        [LLMResponse(text="Qual produto voce comprou e qual o problema?")], [],
        [final(status="AGUARDANDO_CLIENTE", mensagem="Pode nos contar mais?", passos=["Informe o produto"], avisos=[])])
    out = pt.run(TICKET)
    assert llm_a.calls == [] and out.agentes == {}
    assert out.state.status is S.AGUARDANDO_CLIENTE is out.resposta.status
    assert out.classificacao.decision.sem_rota


def test_sem_rota_com_status_nao_permitido_pelo_compositor_vira_erro_explicito():
    pt, *_ = sistema([LLMResponse(text="nao entendi")], [],
                     [final(status="RESOLVIDO", avisos=[]), final(status="RESOLVIDO", avisos=[])])
    out = pt.run(TICKET)
    assert out.state.status is S.ERRO and out.resposta.status is S.ERRO


def test_escalada_pedida_pelo_modelo_leva_a_escalado_humano_mesmo_com_parecer_resolvido():
    pt, _, _, llm_f = sistema(
        [rota("entrega", escalar=True)], [parecer("RESOLVIDO")],
        [final("Um atendente vai assumir.", passos=["Aguarde o contato"])])
    out = pt.run(TICKET)
    assert out.state.status is S.ESCALADO_HUMANO is out.resposta.status
    assert out.resposta.desfecho is Desfecho.IMPOSSIBILIDADE and "ESCALADO_HUMANO" in llm_f.calls[0]["user"]


def test_baixa_confianca_impede_resolvido_e_a_lacuna_chega_ao_compositor_e_ao_usuario():
    pt, _, _, llm_f = sistema(
        [rota("entrega", conf=0.2)], [parecer("RESOLVIDO")],
        [final("Podemos confirmar o assunto?", passos=["Confirme o assunto do chamado"], avisos=["a", "b"])])
    out = pt.run(TICKET)
    assert out.state.status is S.AGUARDANDO_CLIENTE is out.resposta.status
    assert "baixa confianca" in llm_f.calls[0]["user"]
    lacunas = llm_f.calls[0]["tools"][0].parameters["properties"]["avisos"]["items"]["properties"]["lacuna"]
    assert lacunas["enum"] == ["incompleto"] and len(out.resposta.avisos) == 1   # um aviso por tipo de lacuna


# ---------- ciclo 7: falhas registradas, explicadas e refletidas no status ----------
from src.domain.errors import LLMError  # noqa: E402
from src.domain.models import GapType  # noqa: E402


class LLMQuebrado:
    def chat(self, *a, **k):
        raise LLMError("fora do ar")


def _sistema_com(classifier_llm, agents_llm, composer_llm, trace=None):
    r = InMemoryRetriever()
    r.index(BASE)
    return ProcessTicket(Classifier(classifier_llm), build_area_agents(agents_llm, r, k=3, limiares=LIMIARES_BAIXOS, politicas=POLITICA_TESTE),
                         Composer(composer_llm), trace or InMemoryTrace(), retriever=r, k=3)


def test_classificacao_invalida_vira_erro_e_o_compositor_explica_a_falha_ao_usuario():
    llm_f = ScriptedLLM(final("Tivemos um problema ao entender o chamado.", passos=["Tente novamente"],
                              avisos=["Houve uma falha no atendimento automatico."]))
    pt = _sistema_com(ScriptedLLM(rota("promocao"), rota("promocao")), ScriptedLLM(), llm_f)
    out = pt.run(TICKET)
    assert out.state.status is S.ERRO is out.resposta.status
    assert out.state.erros and "classificacao" in out.state.erros[0]
    assert out.resposta.mensagem.startswith("Tivemos um problema")        # texto do compositor, nao fixo
    assert '"tipo": "erro"' in llm_f.calls[0]["user"] and out.agentes == {}


def test_sistema_fora_do_ar_gera_mensagem_estatica_honesta_sem_fingir_resposta():
    out = _sistema_com(LLMQuebrado(), ScriptedLLM(), LLMQuebrado()).run(TICKET)
    assert out.state.status is S.ERRO is out.resposta.status and out.composicao is None
    assert out.resposta.desfecho is Desfecho.IMPOSSIBILIDADE
    assert out.resposta.proximos_passos and out.resposta.avisos
    assert len(out.state.erros) == 2 and "composicao" in out.state.erros[1]


def test_falha_do_compositor_depois_de_pareceres_validos_vira_erro_mas_preserva_o_que_foi_feito():
    out = _sistema_com(ScriptedLLM(rota("entrega")), ScriptedLLM(parecer("RESOLVIDO")), LLMQuebrado()).run(TICKET)
    assert out.state.status is S.ERRO is out.resposta.status      # nao exibe RESOLVIDO sem resposta composta
    assert len(out.state.pareceres) == 1 and out.state.pareceres[0].status_sugerido is S.RESOLVIDO
    assert "composicao" in out.state.erros[-1]


def test_falha_de_um_subagente_leva_o_chamado_a_erro_com_a_lacuna_no_parecer():
    class RetrieverQuebrado:
        def index(self, c): ...

        def search(self, *a, **k):
            from src.domain.errors import RetrievalError
            raise RetrievalError("indice indisponivel")

    llm_f = ScriptedLLM(final("Nao foi possivel analisar agora.", passos=["Tente mais tarde"],
                              avisos=["a", "b"]))
    r = RetrieverQuebrado()
    pt = ProcessTicket(Classifier(ScriptedLLM(rota("entrega"))),
                       build_area_agents(ScriptedLLM(), r), Composer(llm_f), InMemoryTrace(), retriever=r)
    out = pt.run(TICKET)
    assert out.state.status is S.ERRO is out.resposta.status
    assert any("indice indisponivel" in e for e in out.state.erros)   # falha ja na verificacao da rota



# ---------- verificacao do roteamento contra a base (uma vez por chamado) ----------
from src.domain.errors import RetrievalError  # noqa: E402
from src.domain.models import GapType  # noqa: E402


def test_categoria_do_cliente_divergente_da_rota_vira_lacuna_do_roteamento_e_impede_resolvido():
    t = TICKET.model_copy(update={"categoria_informada": "devolucao_ressarcimento"})
    pt, _, _, llm_f = sistema([rota("entrega")], [parecer()], [final(passos=["Confirme o assunto"], avisos=["a", "b"])])
    out = pt.run(t)
    rot = out.state.gaps_roteamento()
    assert [g.tipo for g in rot] == [GapType.CONFLITANTE] and "devolucao_ressarcimento" in rot[0].descricao
    assert out.state.status is S.AGUARDANDO_CLIENTE                    # RESOLVIDO do parecer nao passa
    assert "devolucao_ressarcimento" in llm_f.calls[0]["user"]          # o compositor precisa explicar


def test_categoria_atendida_por_outra_area_da_rota_nao_gera_conflito():
    t = TICKET.model_copy(update={"categoria_informada": "entrega"})
    pt, *_ = sistema([rota("entrega", "defeito")], [parecer(), parecer(fontes=("R3",))], [final()])
    assert pt.run(t).state.gaps_roteamento() == []


def test_falha_da_verificacao_da_base_e_erro_explicito_e_nao_aciona_subagentes():
    class Quebrado(InMemoryRetriever):
        def search(self, *a, **k):
            raise RetrievalError("indice corrompido")
    r = Quebrado()
    llm_a = ScriptedLLM()
    pt = ProcessTicket(Classifier(ScriptedLLM(rota("entrega"))), build_area_agents(llm_a, r, k=3),
                       Composer(ScriptedLLM(final(passos=["Tente de novo"], avisos=["falha"]))), InMemoryTrace(),
                       retriever=r, k=3)
    out = pt.run(TICKET)
    assert out.state.status is S.ERRO and llm_a.calls == []
    assert any("indice corrompido" in e for e in out.state.erros)
