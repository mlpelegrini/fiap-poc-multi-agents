"""SLIs da esteira de CI/CD a partir da API do GitHub Actions (book de métricas, docs/metricas.md).

    python -m infra.metricas_esteira                 # últimos 30 dias, repositório do GITHUB_REPOSITORY ou do gh
    python -m infra.metricas_esteira --dias 7 --repo dono/repo

Usa o `gh` (autenticado pelo GH_TOKEN no Actions). Só leitura. Imprime uma tabela Markdown com cada SLI, o valor
medido e o SLO; com --falhar-fora-do-slo, sai com código 1 se algum SLI estiver fora (para alertar).

SLIs (definições em docs/metricas.md):
- sucesso do CI na main: execuções do ci.yml em push na main concluídas com sucesso / (sucesso + falha);
- duração p95 do CI e do agent gate em PR;
- tempo de deploy p95 até staging (job "Staging", do início do job ao fim, inclui canário e espera);
- tempo de deploy p95 em prod (job "Prod", depois da aprovação);
- lead time p95 do merge até staging no ar (criação da execução do cd.yml até o fim do job de staging);
- taxa de falha de deploy: jobs de deploy concluídos com falha / jobs de deploy concluídos.
"""
from __future__ import annotations

import argparse
import json
import math
import os

# subprocess só chama o gh com argumentos montados aqui.
import subprocess  # nosec B404
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


@dataclass(frozen=True)
class SLI:
    nome: str
    valor: float | None          # None = sem dados no período
    unidade: str                 # "%" ou "min"
    slo: float
    maior_e_melhor: bool
    amostras: int

    @property
    def dentro(self) -> bool | None:
        if self.valor is None:
            return None
        return self.valor >= self.slo if self.maior_e_melhor else self.valor <= self.slo

    def linha(self) -> str:
        fmt = (lambda v: f"{v:.1f}%") if self.unidade == "%" else (lambda v: f"{v:.1f} min")
        alvo = ("≥ " if self.maior_e_melhor else "≤ ") + fmt(self.slo)
        valor = "sem dados" if self.valor is None else fmt(self.valor)
        estado = {True: "✅", False: "❌", None: "—"}[self.dentro]
        return f"| {self.nome} | {valor} | {alvo} | {self.amostras} | {estado} |"


def _hora(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def _minutos(inicio: str | None, fim: str | None) -> float | None:
    if not inicio or not fim:
        return None
    return (_hora(fim) - _hora(inicio)).total_seconds() / 60


def p95(valores: list[float]) -> float | None:
    """Percentil 95 pelo método do posto mais próximo (sem interpolar: sempre um valor observado)."""
    if not valores:
        return None
    ordenados = sorted(valores)
    return ordenados[max(0, math.ceil(0.95 * len(ordenados)) - 1)]


def taxa(sucesso: int, total: int) -> float | None:
    return 100 * sucesso / total if total else None


def _gh(caminho: str, repo: str) -> list[dict]:
    """GET paginado na API (uma lista JSON por página, concatenadas pelo --slurp)."""
    saida = subprocess.run(  # nosec B603 B607
        ["gh", "api", "--paginate", "--slurp", "-X", "GET", f"repos/{repo}/{caminho}"],
        check=True, capture_output=True, text=True, encoding="utf-8").stdout
    return json.loads(saida)


def execucoes(repo: str, workflow: str, desde: datetime) -> list[dict]:
    paginas = _gh(f"actions/workflows/{workflow}/runs?per_page=100&created=>={desde:%Y-%m-%d}", repo)
    return [r for p in paginas for r in p["workflow_runs"]]


def jobs(repo: str, run_id: int) -> list[dict]:
    return [j for p in _gh(f"actions/runs/{run_id}/jobs?per_page=100&filter=latest", repo) for j in p["jobs"]]


def calcular(ci: list[dict], gate: list[dict], cd: list[dict], jobs_cd: dict[int, list[dict]]) -> list[SLI]:
    concluidas = ("success", "failure")
    ci_main = [r for r in ci if r["event"] == "push" and r["head_branch"] == "main" and r["conclusion"] in concluidas]
    ci_pr = [d for r in ci if r["event"] == "pull_request" and r["conclusion"] == "success"
             if (d := _minutos(r.get("run_started_at"), r.get("updated_at"))) is not None]
    gate_pr = [d for r in gate if r["event"] == "pull_request" and r["conclusion"] == "success"
               if (d := _minutos(r.get("run_started_at"), r.get("updated_at"))) is not None]

    deploys: dict[str, list[dict]] = {"staging": [], "prod": []}
    lead_time: list[float] = []
    for r in cd:
        for j in jobs_cd.get(r["id"], []):
            amb = "staging" if j["name"].startswith("Staging") else "prod" if j["name"].startswith("Prod") else None
            if amb and j["conclusion"] in concluidas:
                deploys[amb].append(j)
                if amb == "staging" and j["conclusion"] == "success":
                    if (d := _minutos(r["created_at"], j["completed_at"])) is not None:
                        lead_time.append(d)

    def duracoes(amb: str) -> list[float]:
        return [d for j in deploys[amb] if j["conclusion"] == "success"
                if (d := _minutos(j["started_at"], j["completed_at"])) is not None]

    todos = deploys["staging"] + deploys["prod"]
    falhas = sum(1 for j in todos if j["conclusion"] == "failure")
    return [
        SLI("Sucesso do CI na main", taxa(sum(r["conclusion"] == "success" for r in ci_main), len(ci_main)),
            "%", 90.0, True, len(ci_main)),
        SLI("Duração p95 do CI (PR)", p95(ci_pr), "min", 15.0, False, len(ci_pr)),
        SLI("Duração p95 do agent gate (PR, amostra)", p95(gate_pr), "min", 20.0, False, len(gate_pr)),
        SLI("Lead time p95 do merge até staging no ar", p95(lead_time), "min", 30.0, False, len(lead_time)),
        SLI("Deploy p95 em staging (canário + espera)", p95(duracoes("staging")), "min", 20.0, False,
            len(duracoes("staging"))),
        SLI("Deploy p95 em prod, após aprovação", p95(duracoes("prod")), "min", 25.0, False, len(duracoes("prod"))),
        SLI("Taxa de falha de deploy", taxa(falhas, len(todos)), "%", 20.0, False, len(todos)),
    ]


def relatorio(slis: list[SLI], repo: str, dias: int) -> str:
    linhas = [f"## SLIs da esteira ({repo}, últimos {dias} dias)", "",
              "| SLI | Medido | SLO | Amostras | Status |", "|---|---|---|---|---|"]
    return "\n".join(linhas + [s.linha() for s in slis]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "mlpelegrini/fiap-poc-multi-agents"))
    parser.add_argument("--dias", type=int, default=30)
    parser.add_argument("--falhar-fora-do-slo", action="store_true")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    desde = datetime.now(UTC) - timedelta(days=args.dias)
    cd = execucoes(args.repo, "cd.yml", desde)
    slis = calcular(execucoes(args.repo, "ci.yml", desde), execucoes(args.repo, "agent-gate.yml", desde), cd,
                    {r["id"]: jobs(args.repo, r["id"]) for r in cd})
    texto = relatorio(slis, args.repo, args.dias)
    print(texto)
    if destino := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(destino, "a", encoding="utf-8") as f:
            f.write(texto)
    return 1 if args.falhar_fora_do_slo and any(s.dentro is False for s in slis) else 0


if __name__ == "__main__":
    raise SystemExit(main())
