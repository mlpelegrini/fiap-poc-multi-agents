"""Leave-one-out na base inteira: quao ruidoso e o sinal 'a base sugere outro assunto' para cada criterio.

Rota simulada = area(s) da classe verdadeira do registro (classificador perfeito). Assim, em classes COM tool,
todo conflito disparado e falso positivo. Em classes SEM tool, mede-se quando a base aponta para elas.
Tambem grava o melhor cosseno da busca FILTRADA por area (insumo da calibracao do limiar, C1).
"""
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # raiz do projeto
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

from src.adapters.csv_source import CsvKnowledgeSource  # noqa: E402
from src.adapters.hybrid_retriever import ChromaHybridRetriever  # noqa: E402
from src.bootstrap import Config, carregar_ambiente, criar_embedding  # noqa: E402
from src.domain.area import CLASSES_DA_BASE, areas_da_classe  # noqa: E402

env = carregar_ambiente()
env["LLM_PROVIDER"] = sys.argv[1] if len(sys.argv) > 1 else "anthropic"
cfg = Config.from_env(env)
chamados = [c.model_copy(update={"produto": "", "categoria_produto": ""}) for c in CsvKnowledgeSource(cfg.data_path).load()]
r = ChromaHybridRetriever(criar_embedding(cfg))
r.index(chamados)

SEM_TOOL = {"falsificado", "fraude_vendedor", "outros"}
linhas = []
for c in chamados:
    q = c.texto
    evs = r.search(q, k=5, excluir_ids=frozenset({c.id}))
    rota = areas_da_classe(c.classe)
    cobertas = frozenset().union(*(CLASSES_DA_BASE[a] for a in rota)) if rota else frozenset()
    fora = [e.classe not in cobertas for e in evs]
    maioria_fora = sum(fora) * 2 > len(evs)
    top1_fora = bool(fora) and fora[0]
    filtrado = {}
    for a in rota:
        fe = r.search(q, k=5, classes=CLASSES_DA_BASE[a], excluir_ids=frozenset({c.id}))
        filtrado[a.value] = max((e.score for e in fe), default=0.0)
    sem_filtro_max = max((e.score for e in evs), default=0.0)
    linhas.append({"id": c.id, "classe": c.classe, "tem_tool": c.classe not in SEM_TOOL,
                   "classes_vizinhas": [e.classe for e in evs], "maioria_fora": maioria_fora,
                   "top1_fora": top1_fora, "top1_e_maioria_fora": maioria_fora and top1_fora,
                   "maioria_sem_tool": sum(e.classe in SEM_TOOL for e in evs) * 2 > len(evs),
                   "top1_sem_tool": bool(evs) and evs[0].classe in SEM_TOOL,
                   "max_cos_filtrado": filtrado, "max_cos_sem_filtro": sem_filtro_max})

saida = sys.argv[2] if len(sys.argv) > 2 else "medicao_rota.json"
json.dump(linhas, open(saida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

com = [x for x in linhas if x["tem_tool"]]
sem = [x for x in linhas if not x["tem_tool"]]
print(f"classes COM tool ({len(com)}): falso positivo (rota correta, mas acusa conflito)")
for regra in ("maioria_fora", "top1_fora", "top1_e_maioria_fora"):
    n = sum(x[regra] for x in com)
    print(f"  {regra:22s} {n:3d}/{len(com)} = {n / len(com):.0%}")
print(f"classes SEM tool ({len(sem)}): a base aponta para assunto sem tool")
for regra in ("maioria_sem_tool", "top1_sem_tool"):
    n = sum(x[regra] for x in sem)
    print(f"  {regra:22s} {n:3d}/{len(sem)} = {n / len(sem):.0%}")
both = sum(x["maioria_sem_tool"] and x["top1_sem_tool"] for x in sem)
print(f"  {'top1_e_maioria_sem_tool':22s} {both:3d}/{len(sem)} = {both / len(sem):.0%}")
