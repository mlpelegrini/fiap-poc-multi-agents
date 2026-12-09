from src.application.classifier import Classifier
from src.domain.area import Area
from src.domain.models import Ticket
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, SempreResponde, tool_call

T = Ticket(id="T1", texto="Meu pedido de entrega nunca chegou", produto="Mouse gamer")


def test_rota_vem_do_tool_use_do_modelo_e_registra_a_chamada_original():
    tc = tool_call("defeito", confianca=0.9, justificativa="produto nao funciona")
    llm = ScriptedLLM(LLMResponse(tool_calls=[tc], raw={"provider": "fake"}))
    res = Classifier(llm).classify(T)
    assert res.decision.areas == [Area.DEFEITO]
    assert res.decision.escolhas[0].confianca == 0.9
    assert res.tool_calls == [tc] and res.raw == {"provider": "fake"}


def test_modelo_recebe_as_cinco_tools_e_o_classificador_nao_decide_nada_sozinho():
    # O texto menciona 'entrega', mas a rota e a que o MODELO escolheu: prova de que nao ha palavra-chave.
    llm = ScriptedLLM(LLMResponse(tool_calls=[tool_call("devolucao_ressarcimento", confianca=0.7, justificativa="j")]))
    res = Classifier(llm).classify(T)
    assert res.decision.areas == [Area.DEVOLUCAO_RESSARCIMENTO]
    assert [t.name for t in llm.calls[0]["tools"]] == [a.value for a in Area]


def test_varias_tools_viram_roteamento_multiarea_preservando_cada_chamada():
    a = tool_call("entrega", id="c1", confianca=0.8, justificativa="atraso")
    b = tool_call("defeito", id="c2", confianca=0.7, justificativa="quebrado")
    res = Classifier(ScriptedLLM(LLMResponse(tool_calls=[a, b]))).classify(T)
    assert res.decision.multiarea and res.decision.areas == [Area.ENTREGA, Area.DEFEITO]
    assert res.tool_calls == [a, b]


def test_sem_tool_o_pedido_de_esclarecimento_do_modelo_e_preservado_sem_rota_padrao():
    res = Classifier(ScriptedLLM(LLMResponse(text="Qual produto voce comprou?"))).classify(T)
    assert res.decision.sem_rota and res.decision.areas == []
    assert res.decision.mensagem_modelo == "Qual produto voce comprou?"
    assert res.tool_calls == []


def test_baixa_confianca_e_sinalizacao_de_escalada_ficam_visiveis_na_decisao():
    tc = tool_call("divergente", confianca=0.2, justificativa="incerto", precisa_escalar=True)
    d = Classifier(ScriptedLLM(LLMResponse(tool_calls=[tc]))).classify(T).decision
    assert d.baixa_confianca() and d.precisa_escalar


import pytest  # noqa: E402

from src.domain.errors import ClassificationError  # noqa: E402


@pytest.mark.parametrize("resp", [
    LLMResponse(tool_calls=[tool_call("promocao", confianca=0.9, justificativa="j")]),          # tool inexistente
    LLMResponse(tool_calls=[tool_call("entrega", justificativa="sem confianca")]),               # arg obrigatorio ausente
    LLMResponse(tool_calls=[tool_call("entrega", confianca=7, justificativa="j")]),              # fora de 0..1
    LLMResponse(tool_calls=[tool_call("entrega", confianca="alta", justificativa="j")]),         # tipo errado
    LLMResponse(tool_calls=[tool_call("entrega", id="a", confianca=.9, justificativa="j"),
                            tool_call("entrega", id="b", confianca=.8, justificativa="j")]),     # area repetida
    LLMResponse(),                                                                               # nem tool nem texto
])
def test_resposta_invalida_do_modelo_e_erro_explicito_nunca_rota_silenciosa(resp):
    with pytest.raises(ClassificationError):
        Classifier(SempreResponde(resp)).classify(T)


def test_erro_de_classificacao_carrega_o_tool_use_original_para_auditoria():
    ruim = tool_call("promocao", confianca=0.9, justificativa="j")
    with pytest.raises(ClassificationError) as exc:
        Classifier(SempreResponde(LLMResponse(tool_calls=[ruim]))).classify(T)
    assert exc.value.tool_calls == [ruim, ruim]          # as duas tentativas recusadas


# ---------- uma nova tentativa com feedback da validacao (como subagentes e compositor) ----------
from src.domain.errors import LLMError  # noqa: E402

SEM_JUSTIFICATIVA = LLMResponse(tool_calls=[tool_call("entrega", confianca=0.7)])   # caso real (R00062)
BOA = LLMResponse(tool_calls=[tool_call("entrega", confianca=0.7, justificativa="atraso")])


def test_tool_use_invalido_ganha_nova_tentativa_com_o_motivo_legivel():
    llm = ScriptedLLM(SEM_JUSTIFICATIVA, BOA)
    res = Classifier(llm).classify(T)
    assert res.decision.areas == [Area.ENTREGA] and len(llm.calls) == 2
    fb = llm.calls[1]["user"]
    assert "justificativa" in fb and "VALIDACAO" in fb and "pydantic" not in fb
    assert len(res.tentativas_invalidas) == 1 and len(res.tool_calls) == 2   # as duas chamadas ficam auditaveis


def test_segunda_falha_do_classificador_continua_erro_explicito_com_as_duas_tentativas():
    llm = SempreResponde(SEM_JUSTIFICATIVA)
    with pytest.raises(ClassificationError, match="justificativa") as exc:
        Classifier(llm).classify(T)
    assert len(llm.calls) == 2 and len(exc.value.tool_calls) == 2


def test_falha_de_infraestrutura_no_classificador_nao_e_repetida():
    class Conta:
        calls = 0

        def chat(self, *a, **k):
            Conta.calls += 1
            raise LLMError("timeout")
    with pytest.raises(LLMError):
        Classifier(Conta()).classify(T)
    assert Conta.calls == 1


def test_resposta_sem_tool_nao_e_repetida_porque_e_decisao_valida_do_modelo():
    llm = ScriptedLLM(LLMResponse(text="Qual produto voce comprou?"))
    res = Classifier(llm).classify(T)
    assert res.decision.sem_rota and len(llm.calls) == 1 and res.tentativas_invalidas == []


def test_retentativa_mantem_as_mesmas_cinco_tools_e_nao_sugere_area():
    llm = ScriptedLLM(SEM_JUSTIFICATIVA, BOA)
    Classifier(llm).classify(T)
    assert llm.calls[1]["tools"] == llm.calls[0]["tools"]
    assert llm.calls[1]["system"] == llm.calls[0]["system"]
