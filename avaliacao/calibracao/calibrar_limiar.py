"""C1: calibra `recuperacao_minima` (melhor cosseno da busca FILTRADA por area) com a configuracao atual.

Positivos: cada chamado consultado na area da sua classe (leave-one-out) -> deveria haver caso parecido.
Negativos: o mesmo chamado consultado nas OUTRAS areas (rota errada / assunto sem area) e os textos
fora de escopo da avaliacao consultados em todas as areas.
"""
import json
import os
import statistics
import sys
from pathlib import Path

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # raiz do projeto
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

from src.adapters.csv_source import CsvKnowledgeSource  # noqa: E402
from src.adapters.hybrid_retriever import ChromaHybridRetriever  # noqa: E402
from src.bootstrap import Config, carregar_ambiente, criar_embedding  # noqa: E402
from src.domain.area import CLASSES_DA_BASE, Area  # noqa: E402

env = carregar_ambiente()
env["LLM_PROVIDER"] = sys.argv[1] if len(sys.argv) > 1 else "anthropic"
cfg = Config.from_env(env)
chamados = CsvKnowledgeSource(cfg.data_path).load()
r = ChromaHybridRetriever(criar_embedding(cfg))
r.index(chamados)

pos, neg_area, neg_fora = [], [], []
for c in chamados:
    for a in Area:
        evs = r.search(c.texto, k=5, classes=CLASSES_DA_BASE[a], excluir_ids=frozenset({c.id}))
        m = max((e.score for e in evs), default=0.0)
        (pos if c.classe in CLASSES_DA_BASE[a] else neg_area).append(m)

casos = json.load(open("avaliacao/casos.json", encoding="utf-8"))
fora = [x["texto"] for x in casos if x["tipo"] != "real" and x["categoria"] in ("fora_de_escopo", "ambiguo")]
for t in fora:
    for a in Area:
        evs = r.search(t, k=5, classes=CLASSES_DA_BASE[a])
        neg_fora.append(max((e.score for e in evs), default=0.0))


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


for nome, xs in (("positivos (area certa)", pos), ("negativos (outra area)", neg_area),
                 ("negativos (fora de escopo/ambiguo)", neg_fora)):
    print(f"{nome:36s} n={len(xs):4d}  p05={pct(xs, .05):.3f} p10={pct(xs, .10):.3f} "
          f"mediana={statistics.median(xs):.3f} p90={pct(xs, .90):.3f} max={max(xs):.3f}")

print("\nlimiar | positivos marcados como fraca (falso alarme) | negativos outra area detectados | fora de escopo detectados")
for lim in [x / 100 for x in range(20, 76, 5)]:
    fa = sum(m < lim for m in pos) / len(pos)
    da = sum(m < lim for m in neg_area) / len(neg_area)
    df = sum(m < lim for m in neg_fora) / len(neg_fora)
    print(f"  {lim:.2f} | {fa:6.1%} | {da:6.1%} | {df:6.1%}")

json.dump({"pos": pos, "neg_area": neg_area, "neg_fora": neg_fora},
          open(sys.argv[2] if len(sys.argv) > 2 else "calibracao.json", "w"), indent=0)
