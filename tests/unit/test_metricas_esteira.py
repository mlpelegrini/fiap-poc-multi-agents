"""SLIs da esteira (infra/metricas_esteira.py): cálculo sobre execuções e jobs no formato da API do GitHub."""
from __future__ import annotations

from infra import metricas_esteira as m


def run(id_, evento, branch, conclusao, inicio="2026-12-10T10:00:00Z", fim="2026-12-10T10:05:00Z"):
    return {"id": id_, "event": evento, "head_branch": branch, "conclusion": conclusao,
            "created_at": inicio, "run_started_at": inicio, "updated_at": fim}


def job(nome, conclusao, inicio="2026-12-10T10:02:00Z", fim="2026-12-10T10:12:00Z"):
    return {"name": nome, "conclusion": conclusao, "started_at": inicio, "completed_at": fim}


def test_p95_usa_um_valor_observado():
    assert m.p95([]) is None
    assert m.p95([5.0]) == 5.0
    assert m.p95([float(v) for v in range(1, 21)]) == 19.0
    assert m.p95([float(v) for v in range(1, 101)]) == 95.0


def test_calcula_os_slis_e_compara_com_o_slo():
    ci = [run(1, "push", "main", "success"), run(2, "push", "main", "failure"), run(3, "push", "main", "cancelled"),
          run(4, "pull_request", "x", "success", fim="2026-12-10T10:04:00Z"), run(5, "push", "outra", "failure")]
    gate = [run(6, "pull_request", "x", "success", fim="2026-12-10T10:30:00Z")]
    cd = [run(10, "push", "main", "success"), run(11, "push", "main", "failure")]
    jobs_cd = {10: [job("Imagem (build único no ECR)", "success"), job("Staging / Deploy em staging", "success"),
                    job("Prod (promoção do mesmo digest, com aprovação) / Deploy em prod", "success",
                        "2026-12-10T11:00:00Z", "2026-12-10T11:16:00Z")],
               11: [job("Staging / Deploy em staging", "failure")]}
    slis = {s.nome: s for s in m.calcular(ci, gate, cd, jobs_cd)}

    assert slis["Sucesso do CI na main"].valor == 50.0 and slis["Sucesso do CI na main"].amostras == 2
    assert slis["Sucesso do CI na main"].dentro is False
    assert slis["Duração p95 do CI (PR)"].valor == 4.0 and slis["Duração p95 do CI (PR)"].dentro is True
    assert slis["Duração p95 do agent gate (PR, amostra)"].dentro is False           # 30 min > 20
    assert slis["Lead time p95 do merge até staging no ar"].valor == 12.0              # criação do run → fim do job
    assert slis["Deploy p95 em staging (canário + espera)"].valor == 10.0
    assert slis["Deploy p95 em prod, após aprovação"].valor == 16.0
    falha = slis["Taxa de falha de deploy"]
    assert round(falha.valor, 1) == 33.3 and falha.amostras == 3


def test_relatorio_sem_dados_nao_julga():
    sli = m.SLI("x", None, "min", 10.0, False, 0)
    assert sli.dentro is None and "sem dados" in sli.linha() and "—" in sli.linha()
    texto = m.relatorio([sli], "dono/repo", 7)
    assert "últimos 7 dias" in texto and "| x | sem dados | ≤ 10.0 min | 0 | — |" in texto
