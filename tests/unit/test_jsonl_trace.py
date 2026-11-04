import json

import pytest

from src.adapters.jsonl_trace import JsonlTrace
from src.domain.errors import TraceError
from src.ports.trace import TraceEvent


def ev(ticket_id="T1", **kw):
    return TraceEvent(execucao="r", ticket_id=ticket_id, agente="classificador", etapa="classificacao", **kw)


def test_uma_linha_json_valida_por_evento_em_arquivo_por_chamado(tmp_path):
    t = JsonlTrace(tmp_path)
    t.record(ev("R00144", decisao={"acentuacao": "ação"}))
    t.record(ev("R00144", status="ERRO"))
    linhas = (tmp_path / "R00144.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(linhas) == 2 and all(isinstance(json.loads(x), dict) for x in linhas)
    assert "ação" in linhas[0]  # sem escapar para ç (legivel para auditoria)


@pytest.mark.parametrize("malicioso", ["../../fora", "..\\..\\fora", "/etc/passwd", "a/b", "..", "", "con:x"])
def test_id_do_chamado_nao_escapa_do_diretorio_de_traces(tmp_path, malicioso):
    base = tmp_path / "traces"
    JsonlTrace(base).record(ev(malicioso))
    criados = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(criados) == 1 and base in criados[0].parents
    assert JsonlTrace(base).read(malicioso)  # e o mesmo id le de volta o que gravou


def test_linha_corrompida_e_erro_explicito_nao_ignorada(tmp_path):
    (tmp_path / "T1.jsonl").write_text('{"nao": "e um evento"}\n', encoding="utf-8")
    with pytest.raises(TraceError, match="linha 1"):
        JsonlTrace(tmp_path).read("T1")


def test_falha_de_gravacao_e_erro_explicito(tmp_path):
    arquivo = tmp_path / "ocupado"
    arquivo.write_text("x")          # o 'diretorio' de traces e um arquivo
    with pytest.raises(TraceError, match="nao foi possivel gravar"):
        JsonlTrace(arquivo).record(ev())


def test_escreve_a_cada_evento_sem_esperar_o_fim(tmp_path):
    t = JsonlTrace(tmp_path)
    t.record(ev())
    assert (tmp_path / "T1.jsonl").read_text(encoding="utf-8").count("\n") == 1  # ja em disco


@pytest.mark.parametrize("reservado", ["CON", "nul", "COM1", "lpt9", "aux.x"])
def test_nomes_reservados_do_windows_viram_arquivos_comuns(tmp_path, reservado):
    JsonlTrace(tmp_path).record(ev(reservado))
    arquivos = [p.name for p in tmp_path.iterdir()]
    assert len(arquivos) == 1 and arquivos[0].startswith("_") and arquivos[0].endswith(".jsonl")
    assert JsonlTrace(tmp_path).read(reservado)
