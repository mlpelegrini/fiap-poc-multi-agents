import pytest
from pydantic import ValidationError

from src.domain.models import Evidence, Gap, GapType


def test_evidence_cita_fonte_com_id_e_linha_do_csv():
    e = Evidence(chunk_id="R00144", linha_csv=2, score=0.8, texto="x", classe="entrega")
    assert e.fonte == "chamados-200.csv:R00144 (linha 2)"


def test_evidence_rejeita_score_fora_de_zero_a_um():
    with pytest.raises(ValidationError):
        Evidence(chunk_id="R1", linha_csv=2, score=1.5, texto="x", classe="entrega")


def test_gap_tem_os_cinco_tipos_do_prompt():
    assert {g.value for g in GapType} == {
        "ausente", "incompleto", "conflitante", "recuperacao_fraca", "erro"}
    assert Gap(tipo=GapType.ERRO, descricao="falha na tool").tipo is GapType.ERRO
