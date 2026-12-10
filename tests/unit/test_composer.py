import pytest

from src.application.composer import Composer
from src.application.prompting import REGRA_DADOS
from src.domain.area import Area
from src.domain.coherence import GAP_CLASSIFICACAO_INCERTA, GAP_SEM_REGRA_APLICADA
from src.domain.errors import ComposerError, LLMError
from src.domain.models import Evidence, Gap, GapType, Ticket
from src.domain.parecer import Parecer
from src.domain.resposta import Desfecho
from src.domain.status import TicketStatus as S
from src.ports.llm import LLMResponse
from tests.fakes.llm import ScriptedLLM, SempreResponde, tool_call
from tests.fakes.politicas import APLICADA, REGRA

TICKET = Ticket(id="T1", texto="Meu pedido nao chegou", produto="Mouse")
TEXTO_CRU = "texto cru secreto do caso anterior que nao pode ir ao usuario nem ao compositor"
EV = Evidence(chunk_id="R00077", linha_csv=9, score=0.8, texto=TEXTO_CRU, classe="entrega")


def parecer(status=S.RESOLVIDO, gaps=(GAP_SEM_REGRA_APLICADA,), acoes=()):
    return Parecer(area=Area.ENTREGA, conclusao="Houve atraso na entrega.", status_sugerido=status,
                   evidencias=[EV], regras_aplicadas=[APLICADA], gaps=list(gaps), acoes_cliente=list(acoes))


def resposta_llm(**over):
    args = dict(mensagem="Seu pedido atrasou e vamos acompanhar.", proximos_passos=["Aguarde o contato"],
                avisos=[{"lacuna": "incompleto", "texto": "Nossa base so tem casos anteriores, sem regras formais."}])
    args.update(over)
    return LLMResponse(tool_calls=[tool_call("responder_cliente", **args)], raw={"fake": 1})


def compor(llm, pareceres=None, status=S.RESOLVIDO, gaps_rot=(), msg_modelo=None):
    return Composer(llm).compor(TICKET, pareceres if pareceres is not None else [parecer()], status,
                                list(gaps_rot), msg_modelo)


# ---------- ciclo 3: caminho feliz ----------
def test_status_vem_de_fora_e_define_o_desfecho_unico():
    r = compor(ScriptedLLM(resposta_llm())).resposta
    assert r.status is S.RESOLVIDO and r.desfecho is Desfecho.SOLUCAO
    assert r.mensagem.startswith("Seu pedido") and r.avisos
    assert r.fontes == [EV.fonte, REGRA.fonte]  # auditoria (casos e regras); nao esta no texto


def test_compositor_forca_a_tool_recebe_regra_de_dados_e_nao_ve_trechos_crus_nem_ids():
    llm = ScriptedLLM(resposta_llm())
    res = compor(llm)
    c = llm.calls[0]
    assert c["tool_choice"] == "responder_cliente" and REGRA_DADOS in c["system"]
    assert TEXTO_CRU not in c["user"] and "R00077" not in c["user"]
    assert "Houve atraso na entrega" in c["user"] and "<contexto_do_atendimento>" in c["user"]
    assert res.tool_calls[0].name == "responder_cliente" and res.raw == {"fake": 1}


def test_lacunas_dos_pareceres_e_do_roteamento_sao_entregues_ao_compositor():
    llm = ScriptedLLM(resposta_llm(avisos=[{"lacuna": "incompleto", "texto": "a"},
                                           {"lacuna": "recuperacao_fraca", "texto": "b"}]))
    compor(llm, status=S.AGUARDANDO_CLIENTE, gaps_rot=[GAP_CLASSIFICACAO_INCERTA],
           pareceres=[parecer(S.AGUARDANDO_CLIENTE, acoes=["Envie o pedido"],
                              gaps=[GAP_SEM_REGRA_APLICADA, Gap(tipo=GapType.RECUPERACAO_FRACA, descricao="fraca")])])
    u = llm.calls[0]["user"]
    assert "baixa confianca" in u and "recuperacao_fraca" in u and "Envie o pedido" in u


def test_sem_rota_o_compositor_escolhe_entre_os_status_permitidos_e_ve_a_mensagem_do_classificador():
    llm = ScriptedLLM(resposta_llm(status="AGUARDANDO_CLIENTE", mensagem="Qual produto voce comprou?",
                                   proximos_passos=["Informe o produto"], avisos=[]))
    r = compor(llm, pareceres=[], status=None, msg_modelo="Preciso saber qual produto").resposta
    assert r.status is S.AGUARDANDO_CLIENTE and r.desfecho is Desfecho.INSTRUCOES
    assert "Preciso saber qual produto" in llm.calls[0]["user"]


# ---------- ciclo 4: saidas invalidas viram ComposerError, nunca resposta silenciosa ----------
INVALIDAS = [
    (LLMResponse(text="oi"), "responder_cliente"),
    (LLMResponse(tool_calls=[tool_call("outra", mensagem="m")]), "responder_cliente"),
    (resposta_llm(mensagem="  "), "mensagem"),
    (resposta_llm(proximos_passos="nao e lista"), "proximos_passos"),
    (resposta_llm(avisos=[]), "avisos"),                                   # lacuna nao explicada
    (resposta_llm(mensagem="Conforme o caso R00077 isso se resolve."), "vazamento"),
    (resposta_llm(mensagem="Outro cliente relatou: texto cru secreto do caso anterior que nao pode ir"), "vazamento"),
    (resposta_llm(mensagem="Usamos o RAG para analisar."), "vazamento"),
    (resposta_llm(mensagem="Score de similaridade baixo."), "vazamento"),
    (resposta_llm(status="IMPOSSIVEL"), "status"),                         # nao pode mudar o status decidido
]


@pytest.mark.parametrize("resp,trecho", INVALIDAS)
def test_saida_invalida_do_compositor_e_erro_explicito(resp, trecho):
    with pytest.raises(ComposerError, match=trecho):
        compor(SempreResponde(resp))


def test_nao_resolvido_sem_proximo_passo_e_erro():
    with pytest.raises(ComposerError, match="proximo"):
        compor(SempreResponde(resposta_llm(proximos_passos=[])), status=S.IMPOSSIVEL,
               pareceres=[parecer(S.IMPOSSIVEL)])


@pytest.mark.parametrize("status_modelo", [None, "RESOLVIDO", "ERRO", "TALVEZ"])
def test_sem_rota_exige_status_permitido(status_modelo):
    kw = {"status": status_modelo} if status_modelo else {}
    with pytest.raises(ComposerError, match="status"):
        compor(SempreResponde(resposta_llm(avisos=[], **kw)), pareceres=[], status=None, msg_modelo="m")


def test_falha_do_llm_vira_composer_error_com_a_causa():
    class Quebrado:
        def chat(self, *a, **k):
            raise LLMError("timeout")
    with pytest.raises(ComposerError, match="timeout"):
        Composer(Quebrado()).compor(TICKET, [parecer()], S.RESOLVIDO, [], None)


# ---------- tool coerente com quem decide o status ----------
def test_com_status_decidido_a_tool_nem_oferece_o_campo_status():
    llm = ScriptedLLM(resposta_llm())
    compor(llm, status=S.ESCALADO_HUMANO)
    props = llm.calls[0]["tools"][0].parameters["properties"]
    assert "status" not in props                      # o dominio decidiu: o modelo nao tem o que contradizer


def test_sem_rota_a_tool_oferece_o_campo_status():
    llm = ScriptedLLM(resposta_llm(status="IMPOSSIVEL", avisos=[]))
    compor(llm, pareceres=[], status=None, msg_modelo="m")
    assert "status" in llm.calls[0]["tools"][0].parameters["properties"]


def test_status_extra_do_modelo_com_status_decidido_continua_sendo_erro_explicito():
    with pytest.raises(ComposerError, match="mudar"):
        compor(SempreResponde(resposta_llm(status="IMPOSSIVEL")), status=S.ESCALADO_HUMANO)


def test_composer_error_carrega_o_tool_use_rejeitado():
    with pytest.raises(ComposerError) as e:
        compor(SempreResponde(resposta_llm(proximos_passos="solto")), status=S.IMPOSSIVEL)
    assert e.value.tool_calls and e.value.tool_calls[0].arguments["proximos_passos"] == "solto"


def test_sem_rota_o_campo_status_e_obrigatorio_e_vem_primeiro_na_tool():
    llm = ScriptedLLM(resposta_llm(status="IMPOSSIVEL", avisos=[]))
    compor(llm, pareceres=[], status=None, msg_modelo="m")
    p = llm.calls[0]["tools"][0].parameters
    assert "status" in p["required"] and next(iter(p["properties"])) == "status"


@pytest.mark.parametrize("resp, status", [
    (resposta_llm(status="IMPOSSIVEL"), S.ESCALADO_HUMANO),                       # tenta mudar o status
    (resposta_llm(avisos=[]), S.IMPOSSIVEL),                                      # avisos insuficientes
    (resposta_llm(mensagem="veja o caso R00077"), S.IMPOSSIVEL),                  # vazamento
])
def test_toda_recusa_do_compositor_guarda_o_tool_use_rejeitado(resp, status):
    with pytest.raises(ComposerError) as e:
        compor(SempreResponde(resp), status=status)
    assert e.value.tool_calls and e.value.tool_calls[0].name == "responder_cliente"


# ---------- uma re-tentativa com feedback da validacao ----------
def test_vazamento_ganha_uma_nova_tentativa_sem_devolver_o_id_ao_modelo():
    ruim = resposta_llm(mensagem="Conforme o caso R00077 isso se resolve.")
    llm = ScriptedLLM(ruim, resposta_llm())
    res = compor(llm)
    assert res.resposta.status is S.RESOLVIDO and len(llm.calls) == 2
    fb = llm.calls[1]["user"]
    assert "reescreva" in fb.lower() and "R00077" not in fb      # o feedback nao reintroduz o dado interno
    assert len(res.tentativas_invalidas) == 1 and len(res.tool_calls) == 2


def test_avisos_insuficientes_ganham_nova_tentativa_com_o_motivo():
    llm = ScriptedLLM(resposta_llm(avisos=[]), resposta_llm())
    res = compor(llm)
    assert "avisos" in llm.calls[1]["user"] and res.resposta.avisos


def test_nova_tentativa_pede_a_resposta_completa():
    # R00092/AV-15: a 1a tentativa errou os avisos; a 2a trouxe so os avisos e proximos_passos vazio
    llm = ScriptedLLM(resposta_llm(avisos=[]), resposta_llm())
    compor(llm)
    assert "COMPLETA" in llm.calls[1]["user"] and "todos os campos" in llm.calls[1]["user"]


def test_segunda_falha_levanta_erro_com_as_duas_tentativas_registradas():
    llm = SempreResponde(resposta_llm(avisos=[]))
    with pytest.raises(ComposerError) as e:
        compor(llm)
    assert len(llm.calls) == 2 and len(e.value.tool_calls) == 2
    assert "avisos" in str(e.value)


def test_falha_de_infraestrutura_no_compositor_nao_e_repetida():
    class Conta:
        n = 0

        def chat(self, *a, **k):
            Conta.n += 1
            raise LLMError("timeout")
    with pytest.raises(ComposerError):
        Composer(Conta()).compor(TICKET, [parecer()], S.RESOLVIDO, [], None)
    assert Conta.n == 1


def test_primeira_tentativa_boa_nao_tem_tentativas_invalidas():
    llm = ScriptedLLM(resposta_llm())
    res = compor(llm)
    assert res.tentativas_invalidas == [] and len(llm.calls) == 1



def test_id_de_regra_da_politica_na_resposta_e_vazamento():
    with pytest.raises(ComposerError, match="vazamento"):
        compor(SempreResponde(resposta_llm(mensagem="Conforme a regra POL-TESTE-01, voce tem direito.")))


def test_sem_proximo_passo_o_feedback_do_retry_diz_claramente_o_que_falta():
    llm = ScriptedLLM(resposta_llm(proximos_passos=[]), resposta_llm())
    res = compor(llm, status=S.IMPOSSIVEL, pareceres=[parecer(S.IMPOSSIVEL)])
    fb = llm.calls[1]["user"]
    assert "proximos_passos" in fb and "validation error" not in fb
    assert res.resposta.proximos_passos


def test_tool_avisa_que_proximos_passos_e_obrigatorio_fora_do_resolvido():
    from src.application.composer import RESPONDER_TOOL
    assert "RESOLVIDO" in RESPONDER_TOOL.parameters["properties"]["proximos_passos"]["description"]


# ---------- avisos estruturados: cada aviso explica uma lacuna REAL do caso ----------
FRACA = Gap(tipo=GapType.RECUPERACAO_FRACA, descricao="fraca")


def aviso(lacuna, texto="Explicacao simples ao cliente."):
    return {"lacuna": lacuna, "texto": texto}


def _enum_da_tool(llm):
    itens = llm.calls[0]["tools"][0].parameters["properties"]["avisos"]["items"]
    return itens["properties"]["lacuna"].get("enum")


def test_tool_so_oferece_os_tipos_de_lacuna_presentes_no_caso():
    llm = ScriptedLLM(resposta_llm(avisos=[aviso("incompleto"), aviso("recuperacao_fraca")]))
    compor(llm, status=S.AGUARDANDO_CLIENTE,
           pareceres=[parecer(S.AGUARDANDO_CLIENTE, acoes=["Envie"], gaps=[GAP_SEM_REGRA_APLICADA, FRACA])])
    assert _enum_da_tool(llm) == ["incompleto", "recuperacao_fraca"]


def test_avisos_chegam_ao_cliente_como_textos():
    r = compor(ScriptedLLM(resposta_llm(avisos=[aviso("incompleto", "Nao ha regra direta para o seu caso.")]))).resposta
    assert r.avisos == ["Nao ha regra direta para o seu caso."]


def test_aviso_sobre_lacuna_que_nao_existe_no_caso_e_recusado():
    # o caso so tem 'incompleto': um aviso de 'erro' diria ao cliente que houve falha sem ter havido
    ruim = resposta_llm(avisos=[aviso("incompleto"), aviso("erro", "Houve uma falha no atendimento.")])
    with pytest.raises(ComposerError, match="erro"):
        compor(SempreResponde(ruim))


def test_sem_lacunas_nenhum_aviso_e_aceito():
    llm = SempreResponde(resposta_llm(avisos=[aviso("erro", "Houve uma falha.")]))
    with pytest.raises(ComposerError, match="lacuna"):
        compor(llm, pareceres=[parecer(gaps=())])


def test_sem_lacunas_a_tool_nem_oferece_avisos_e_a_resposta_sem_o_campo_e_aceita():
    # o modelo nao tem o que explicar: oferecer o campo o levava a inventar lacuna (medido: 8 de 37 casos)
    sem = LLMResponse(tool_calls=[tool_call("responder_cliente", mensagem="Resolvido.", proximos_passos=["Nada"])])
    llm = ScriptedLLM(sem)
    r = compor(llm, pareceres=[parecer(gaps=())]).resposta
    p = llm.calls[0]["tools"][0].parameters
    assert "avisos" not in p["properties"] and "avisos" not in p["required"] and r.avisos == []


def test_sem_lacunas_e_sem_avisos_a_resposta_e_aceita():
    r = compor(ScriptedLLM(resposta_llm(avisos=[])), pareceres=[parecer(gaps=())]).resposta
    assert r.avisos == []


def test_tipo_de_lacuna_presente_e_nao_explicado_e_recusado_nomeando_o_tipo():
    ruim = resposta_llm(avisos=[aviso("incompleto")])
    with pytest.raises(ComposerError, match="recuperacao_fraca"):
        compor(SempreResponde(ruim), status=S.AGUARDANDO_CLIENTE,
               pareceres=[parecer(S.AGUARDANDO_CLIENTE, acoes=["Envie"], gaps=[GAP_SEM_REGRA_APLICADA, FRACA])])


@pytest.mark.parametrize("item", ["texto solto", {"lacuna": "incompleto"}, {"lacuna": "incompleto", "texto": "  "},
                                  {"texto": "sem tipo"}])
def test_aviso_mal_formado_e_recusado(item):
    with pytest.raises(ComposerError, match="avisos"):
        compor(SempreResponde(resposta_llm(avisos=[item])))


def test_aviso_errado_ganha_nova_tentativa_com_o_motivo():
    ruim = resposta_llm(avisos=[aviso("incompleto"), aviso("erro")])
    llm = ScriptedLLM(ruim, resposta_llm())
    res = compor(llm)
    assert "erro" in llm.calls[1]["user"] and len(res.tentativas_invalidas) == 1


def test_prompt_explica_cada_tipo_de_lacuna_e_nao_sugere_falha_sem_erro():
    from src.application.composer import _SYSTEM
    for tipo in GapType:
        assert tipo.value in _SYSTEM
    assert "houve uma falha" not in _SYSTEM.lower()


def test_feedback_de_aviso_faltante_lista_todas_as_lacunas_exigidas_e_nao_so_a_faltante():
    # caso real (R00042): o feedback citava so a faltante e a nova tentativa esquecia outra
    gaps = [GAP_SEM_REGRA_APLICADA, FRACA, Gap(tipo=GapType.AUSENTE, descricao="falta a data")]
    llm = ScriptedLLM(resposta_llm(avisos=[aviso("incompleto"), aviso("ausente")]),
                      resposta_llm(avisos=[aviso("incompleto"), aviso("ausente"), aviso("recuperacao_fraca")]))
    compor(llm, status=S.AGUARDANDO_CLIENTE, pareceres=[parecer(S.AGUARDANDO_CLIENTE, acoes=["Envie"], gaps=gaps)])
    fb = llm.calls[1]["user"]
    assert "recuperacao_fraca" in fb and "ausente, incompleto, recuperacao_fraca" in fb


def test_sem_area_suspeita_de_fraude_do_vendedor_orienta_escalada():
    # R00064: contato "do vendedor" pedindo dados do cartao, sem area -> deve ir para um atendente
    from src.application.composer import _SYSTEM
    assert "fraude ou golpe do vendedor" in _SYSTEM and "ESCALADO_HUMANO: um atendente" in _SYSTEM
