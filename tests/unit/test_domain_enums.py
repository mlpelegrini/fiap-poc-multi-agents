from src.domain.area import Area
from src.domain.status import TicketStatus


def test_area_tem_exatamente_as_cinco_ferramentas_de_negocio():
    assert {a.value for a in Area} == {
        "artigo_proibido", "devolucao_ressarcimento", "divergente", "defeito", "entrega"}


def test_status_finais_do_prompt_mais_estado_inicial_nao_final():
    finais = {s.value for s in TicketStatus if s.is_final}
    assert finais == {"RESOLVIDO", "AGUARDANDO_CLIENTE", "IMPOSSIVEL", "ESCALADO_HUMANO", "ERRO"}
    assert not TicketStatus.EM_ANALISE.is_final
