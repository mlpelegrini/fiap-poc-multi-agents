from src.application.classifier import classifier_tools
from src.domain.area import Area


def test_cinco_ferramentas_uma_por_area_com_o_nome_da_area():
    tools = classifier_tools()
    assert [t.name for t in tools] == [a.value for a in Area]


def test_cada_ferramenta_exige_confianca_e_justificativa_e_descreve_a_area():
    for t in classifier_tools():
        props, req = t.parameters["properties"], set(t.parameters["required"])
        assert {"confianca", "justificativa"} <= req
        assert props["confianca"]["type"] == "number"
        assert props["confianca"]["minimum"] == 0 and props["confianca"]["maximum"] == 1
        assert "precisa_escalar" in props and "precisa_escalar" not in req
        assert len(t.description) > 40
