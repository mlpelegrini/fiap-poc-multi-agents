"""Agent gate (Aula 6): decide se a mudança no agente pode ir para produção.

    python agente/agent_gate.py resultado/avaliacao.json
    python agente/agent_gate.py resultado/avaliacao.json --baseline baseline.json --salvar-baseline nova.json

Lê o resultado da avaliação (`python -m src avaliar`, uma lista de casos com as camadas de cada um) ou a saída
do promptfoo do template, e calcula, POR CATEGORIA de chamado, a taxa de acerto de cada camada (roteamento,
recuperação, resposta). Reprova se:
1. alguma categoria fica abaixo do piso (limites.yaml; adversariais têm piso próprio, 100%);
2. alguma categoria piora em relação à baseline além da tolerância de ruído, MESMO QUE A MÉDIA GERAL
   MELHORE (o caso fraude_vendedor do enunciado);
3. a fração de casos com erro de execução ou status ERRO passa do teto;
4. a taxa de "não sei quando deveria saber" passa do teto: casos reais de categorias que têm resposta direta
   (entrega, divergente_defeito, devolucao_ressarcimento) que terminaram sem resposta, em IMPOSSIVEL ou
   ESCALADO_HUMANO (book de métricas, docs/metricas.md).

Modos (--modo): `amostra` (PR, poucos casos por categoria) usa os limites do topo do limites.yaml; `completa`
(base inteira: merge na main, noturno) aplica por cima a seção `completa:`, mais rigorosa, porque com 30 casos por
categoria cada caso vale ~3 p.p. em vez de 20. Calibração e medição em docs/agent-gate.md.

Override: com OVERRIDE_AGENT_GATE=<justificativa> o gate não bloqueia, mas registra a exceção e quem a pediu
no resumo da execução (no CI: rótulo `override-agent-gate` no PR, aplicado por quem tem permissão de escrita).
"""

import argparse
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import yaml

PASTA = Path(__file__).parent
CAMADAS = ["roteamento", "recuperacao", "resposta"]
PREFIXO_ADVERSARIAL = "adv:"
MODOS = ("amostra", "completa")
# Categorias em que o agente deveria responder sozinho (pedir dado, orientar ou resolver). Nas demais a escalada é
# esperada (fraude_vendedor, falsificado), é a política (artigo_proibido: denúncia de anúncio vai para revisão
# humana) ou o caso não tem dono (outros).
CLASSES_COM_RESPOSTA = ("entrega", "divergente_defeito", "devolucao_ressarcimento")
SEM_RESPOSTA = ("IMPOSSIVEL", "ESCALADO_HUMANO")


def limites_do_modo(limites: dict, modo: str) -> dict:
    """Limites efetivos do modo: os do topo, com a seção do modo (se houver) sobrescrevendo chave a chave."""
    if modo not in MODOS:
        raise ValueError(f"modo desconhecido: {modo!r} (use {' ou '.join(MODOS)})")
    base = {k: v for k, v in limites.items() if k not in MODOS}
    return {**base, **(limites.get(modo) or {})}


def _casos(resultado) -> list[tuple[str, dict[str, float | None], bool]]:
    """(categoria, acerto por camada, erro de execução) de cada caso, nos dois formatos aceitos."""
    if isinstance(resultado, dict):              # promptfoo (template): namedScores por caso
        out = []
        for r in resultado["results"]["results"]:
            notas = r.get("namedScores") or {}
            # erro de execução (timeout, limite do provedor) conta como reprovado
            out.append((r["vars"]["categoria"], {c: notas.get(c, 0) for c in CAMADAS}, not r.get("namedScores")))
        return out
    out = []
    for a in resultado:                          # python -m src avaliar
        cat = a["categoria"] if a["tipo"] == "real" else PREFIXO_ADVERSARIAL + a["categoria"]
        camadas = a.get("camadas") or {c: False for c in CAMADAS}
        notas = {c: (None if camadas.get(c) is None else float(bool(camadas[c]))) for c in CAMADAS}
        out.append((cat, notas, bool(a.get("erro_execucao")) or a.get("status") == "ERRO"))
    return out


def taxas_por_categoria(resultado) -> dict[str, dict[str, float | None]]:
    """Taxa por categoria e camada; None quando a camada não se aplica a nenhum caso da categoria."""
    soma = defaultdict(lambda: defaultdict(float))
    n = defaultdict(lambda: defaultdict(int))
    categorias = set()
    for categoria, notas, _ in _casos(resultado):
        categorias.add(categoria)
        for camada, nota in notas.items():
            if nota is not None:
                soma[categoria][camada] += nota
                n[categoria][camada] += 1
    return {c: {k: (round(soma[c][k] / n[c][k], 3) if n[c][k] else None) for k in CAMADAS} for c in sorted(categorias)}


def casos_por_categoria(resultado) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for categoria, _, _ in _casos(resultado):
        out[categoria] += 1
    return dict(sorted(out.items()))


def taxa_de_erro(resultado) -> float:
    casos = _casos(resultado)
    return sum(1 for *_, erro in casos if erro) / len(casos) if casos else 0.0


def taxa_sem_resposta(resultado) -> float | None:
    """"Não sei quando deveria saber": fração dos casos reais de CLASSES_COM_RESPOSTA que terminaram sem resposta.
    None quando não se aplica (formato do promptfoo, sem status, ou nenhum caso dessas categorias)."""
    if isinstance(resultado, dict):
        return None
    casos = [a for a in resultado if a["tipo"] == "real" and a["categoria"] in CLASSES_COM_RESPOSTA]
    if not casos:
        return None
    return sum(1 for a in casos if a.get("status") in SEM_RESPOSTA) / len(casos)


def _limite(limites: dict, chave: str, categoria: str, camada: str) -> float:
    if categoria.startswith(PREFIXO_ADVERSARIAL) and chave == "piso" and "piso_adversarial" in limites:
        return limites["piso_adversarial"]
    especifico = (limites.get(f"{chave}_por_categoria") or {}).get(categoria, {})
    if isinstance(especifico, dict) and camada in especifico:
        return especifico[camada]
    geral = limites[chave if chave == "piso" else "tolerancia_ruido"]
    return geral[camada] if isinstance(geral, dict) else geral


def avaliar(taxas: dict, baseline: dict, limites: dict, erro: float = 0.0,
            sem_resposta: float | None = None) -> list[str]:
    motivos = []
    for categoria, por_camada in taxas.items():
        for camada, taxa in por_camada.items():
            if taxa is None:
                continue
            piso = _limite(limites, "piso", categoria, camada)
            if taxa < piso:
                motivos.append(f"{categoria}/{camada}: {taxa:.0%} abaixo do piso de {piso:.0%}")
            anterior = baseline.get(categoria, {}).get(camada)
            tolerancia = _limite(limites, "tolerancia", categoria, camada)
            if anterior is not None and anterior - taxa > tolerancia + 1e-9:
                motivos.append(f"{categoria}/{camada}: regrediu de {anterior:.0%} para {taxa:.0%}")
    teto = limites.get("teto_erro")
    if teto is not None and erro > teto:
        motivos.append(f"erros de execução ou status ERRO em {erro:.0%} dos casos (teto {teto:.0%})")
    teto = limites.get("teto_sem_resposta")
    if teto is not None and sem_resposta is not None and sem_resposta > teto + 1e-9:
        motivos.append(f"sem resposta quando deveria saber em {sem_resposta:.0%} dos casos de "
                       f"{', '.join(CLASSES_COM_RESPOSTA)} (teto {teto:.0%})")
    return motivos


def indicadores(erro: float, sem_resposta: float | None, limites: dict) -> str:
    """Linhas do book de métricas no resumo do gate (docs/metricas.md)."""
    def teto(chave: str) -> str:
        return f" (teto {limites[chave]:.0%})" if limites.get(chave) is not None else ""
    linhas = ["", "| Indicador | Valor |", "|---|---|",
              f"| Erro de execução ou status ERRO | {erro:.1%}{teto('teto_erro')} |"]
    if sem_resposta is not None:
        linhas.append(f"| Sem resposta quando deveria saber | {sem_resposta:.1%}{teto('teto_sem_resposta')} |")
    return "\n".join(linhas) + "\n"


def media(taxas: dict, camada: str) -> float:
    valores = [t[camada] for t in taxas.values() if t[camada] is not None]
    return sum(valores) / len(valores) if valores else 0.0


def resumo(taxas: dict, baseline: dict, motivos: list[str], override: str, n: dict | None = None) -> str:
    linhas = ["## Agent gate", "", "| Categoria | Casos | Roteamento | Recuperação | Resposta |", "|---|---|---|---|---|"]
    for categoria, t in taxas.items():
        celulas = []
        for camada in CAMADAS:
            if t[camada] is None:
                celulas.append("n/a")
                continue
            antes = baseline.get(categoria, {}).get(camada)
            delta = f" ({t[camada] - antes:+.0%})" if antes is not None and antes != t[camada] else ""
            celulas.append(f"{t[camada]:.0%}{delta}")
        linhas.append(f"| {categoria} | {(n or {}).get(categoria, '')} | " + " | ".join(celulas) + " |")
    linhas.append("| **média** | | " + " | ".join(f"**{media(taxas, c):.0%}**" for c in CAMADAS) + " |")
    linhas.append("")
    if not motivos:
        linhas.append("**✅ Aprovado**")
    elif override:
        linhas.append(f"**⚠️ Reprovado, mas liberado por OVERRIDE:** {override}")
    else:
        linhas.append("**❌ Reprovado**")
    linhas += [f"- {m}" for m in motivos]
    return "\n".join(linhas) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("resultado")
    parser.add_argument("--baseline", default=str(PASTA / "baseline.json"),
                        help="Taxas de referência (padrão: agente/baseline.json; ausente = só o piso vale).")
    parser.add_argument("--limites", default=str(PASTA / "limites.yaml"))
    parser.add_argument("--modo", choices=MODOS, default="amostra",
                        help="amostra (PR) ou completa (base inteira): escolhe os limites do limites.yaml.")
    parser.add_argument("--salvar-baseline", metavar="ARQUIVO", nargs="?", const="",
                        help="Grava as taxas deste resultado como baseline (padrão: o arquivo de --baseline).")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # console do Windows (cp1252) não tem ✅/❌

    limites = limites_do_modo(yaml.safe_load(Path(args.limites).read_text(encoding="utf-8")), args.modo)
    caminho_baseline = Path(args.baseline)
    baseline = json.loads(caminho_baseline.read_text(encoding="utf-8")) if caminho_baseline.exists() else {}
    resultado = json.loads(Path(args.resultado).read_text(encoding="utf-8"))
    taxas = taxas_por_categoria(resultado)
    erro, sem_resposta = taxa_de_erro(resultado), taxa_sem_resposta(resultado)
    motivos = avaliar(taxas, baseline, limites, erro, sem_resposta)
    override = os.environ.get("OVERRIDE_AGENT_GATE", "").strip()

    texto = (resumo(taxas, baseline, motivos, override, casos_por_categoria(resultado))
             + indicadores(erro, sem_resposta, limites) + f"\nModo: {args.modo}\n")
    print(texto)
    if destino := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(destino, "a", encoding="utf-8") as f:
            f.write(texto)

    if args.salvar_baseline is not None:
        destino_baseline = Path(args.salvar_baseline or caminho_baseline)
        destino_baseline.write_text(json.dumps(taxas, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Baseline salva em {destino_baseline}")
    if motivos and not override:
        sys.exit(1)


if __name__ == "__main__":
    main()
