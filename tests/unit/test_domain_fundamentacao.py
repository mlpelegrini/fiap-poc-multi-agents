"""O atendente so pode citar numeros (prazos, valores, datas) que existam nas fontes do atendimento."""
from src.domain.fundamentacao import numeros_nao_fundamentados as nf


def test_texto_sem_numeros_e_sempre_fundamentado():
    assert nf("Ola! Como posso ajudar?", []) == []


def test_numero_citado_que_nao_esta_em_nenhuma_fonte_e_apontado():
    assert nf("Seu reembolso sai em 30 dias.", ["pedido P1 comprado em 2026-05-01"]) == ["30"]


def test_numero_presente_nas_fontes_e_aceito_inclusive_em_formatos_diferentes():
    fontes = ["valor R$ 20,00", "data 2026-05-01", "protocolo QC-20261102-AB12CD"]
    assert nf("Compra de R$ 20,00 em 01/05/2026, protocolo QC-20261102-AB12CD.", fontes) == []


def test_numeros_de_um_digito_sao_ignorados():
    assert nf("Envie 1 foto e 2 videos.", []) == []


def test_resultado_sem_duplicatas_em_ordem_de_aparicao():
    assert nf("Em 45 dias, ou melhor, 45 dias; ate 90.", []) == ["45", "90"]


def test_ignora_caixa_e_pontuacao_ao_comparar():
    assert nf("Pedido PED-9F3A1B2C.", ["id PED-9F3A1B2C"]) == []
