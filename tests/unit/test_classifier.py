from src.application.classifier import Classifier
from src.domain.area import Area
from src.domain.models import Ticket
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, tool_call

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
        Classifier(ScriptedLLM(resp)).classify(T)


def test_erro_de_classificacao_carrega_o_tool_use_original_para_auditoria():
    ruim = tool_call("promocao", confianca=0.9, justificativa="j")
    with pytest.raises(ClassificationError) as exc:
        Classifier(ScriptedLLM(LLMResponse(tool_calls=[ruim]))).classify(T)
    assert exc.value.tool_calls == [ruim]
