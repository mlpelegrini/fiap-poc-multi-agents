"""Divergencia entre o relato e os dados do pedido, apontada pelo agente de area, vira lacuna conflitante."""
from src.application.area_agent import PARECER_TOOL
from src.domain.models import GapType
from src.domain.status import TicketStatus as S
from tests.unit.test_area_agent import TICKET, agente, parecer_call
from tests.fakes.llm import ScriptedLLM

COM_PEDIDO = TICKET.model_copy(update={"pedido_status": "ENTREGUE", "data_compra": "2026-05-01"})


def test_tool_declara_dados_conflitantes_como_lista_opcional_de_textos():
    prop = PARECER_TOOL.parameters["properties"]["dados_conflitantes"]
    assert prop["type"] == "array" and prop["items"] == {"type": "string"}
    assert "dados_conflitantes" not in PARECER_TOOL.parameters["required"]


def test_conflitos_informados_viram_lacuna_conflitante_com_o_texto_do_modelo():
    llm = ScriptedLLM(parecer_call(status_sugerido="ESCALADO_HUMANO", acoes_cliente=[],
                                   dados_conflitantes=["relato diz que nao chegou, mas o pedido consta ENTREGUE"]))
    p = agente(llm).run(COM_PEDIDO).parecer
    (g,) = [g for g in p.gaps if g.tipo is GapType.CONFLITANTE and "ENTREGUE" in g.descricao]
    assert "relato" in g.descricao and p.status_sugerido is S.ESCALADO_HUMANO


def test_resolvido_com_conflito_declarado_vira_erro_explicito_sem_apagar_a_lacuna():
    llm = ScriptedLLM(parecer_call(status_sugerido="RESOLVIDO", acoes_cliente=[], dados_conflitantes=["x diverge de y"]))
    p = agente(llm).run(COM_PEDIDO).parecer
    assert p.status_sugerido is S.ERRO
    assert GapType.CONFLITANTE in {g.tipo for g in p.gaps} and GapType.ERRO in {g.tipo for g in p.gaps}


def test_itens_vazios_sao_ignorados_e_sem_itens_nao_ha_lacuna_nova():
    llm = ScriptedLLM(parecer_call(dados_conflitantes=["  ", ""]))
    p = agente(llm).run(COM_PEDIDO).parecer
    assert not [g for g in p.gaps if g.tipo is GapType.CONFLITANTE]


def test_dados_conflitantes_fora_do_contrato_viram_erro_de_saida_invalida():
    p = agente(ScriptedLLM(parecer_call(dados_conflitantes="texto solto"))).run(COM_PEDIDO).parecer
    assert p.status_sugerido is S.ERRO and any("dados_conflitantes" in g.descricao for g in p.gaps)
