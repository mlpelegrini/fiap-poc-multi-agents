from src.application.area_prompts import AREA_PROMPTS
from src.application.prompting import REGRA_DADOS
from src.domain.area import Area


def test_cada_area_tem_prompt_de_sistema_proprio_e_distinto():
    assert set(AREA_PROMPTS) == set(Area)
    assert len(set(AREA_PROMPTS.values())) == 5


def test_todos_os_prompts_tratam_ticket_e_casos_como_dados_e_proibem_inventar_politica():
    for area, prompt in AREA_PROMPTS.items():
        assert REGRA_DADOS in prompt, area
        assert area.value in prompt, area
        assert "emitir_parecer" in prompt, area
        assert "nao invente" in prompt.lower(), area
        assert "nao ha politica" in prompt.lower(), area


def test_prompts_orientam_o_que_pedir_ao_cliente_especificamente_por_area():
    # o bloco 'dados uteis' difere entre areas (nao e um texto unico com o nome trocado)
    trechos = {a: p.split("DADOS UTEIS")[1] for a, p in AREA_PROMPTS.items()}
    assert len(set(trechos.values())) == 5
