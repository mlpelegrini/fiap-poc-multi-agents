"""Mede a recuperacao das politicas com as 62 perguntas de referencia de KM&PE (avaliacao controlada).

Acerto = algum trecho recuperado contem a resposta anotada (resposta_referencia), como na disciplina.
Compara: curadoria + vigencia na data da pergunta (configuracao do sistema) x curadoria sem filtro de vigencia.

Uso (na raiz do projeto, com o .env preenchido):
    python -m avaliacao.politicas.medir_recuperacao            # provedor do .env
    LLM_PROVIDER=openai python -m avaliacao.politicas.medir_recuperacao
Grava avaliacao/politicas/resultados/recuperacao_<provedor>.json.
"""
import csv
import json
import os
from pathlib import Path

from src.adapters.central_documentos import PoliticaCentral, carregar_central
from src.bootstrap import RAIZ, Config, carregar_ambiente, criar_embedding

PERGUNTAS = Path(__file__).with_name("perguntas-referencia.csv")
KS = (1, 3, 5, 8)


def main() -> None:
    env = carregar_ambiente()
    os.environ.update({k: v for k, v in env.items() if k not in os.environ})
    cfg = Config.from_env(env)
    docs, trechos = carregar_central(RAIZ / "data" / "central-documentos", RAIZ / "data" / "curadoria-central.json")
    central = PoliticaCentral(docs, trechos, criar_embedding(cfg))
    perguntas = list(csv.DictReader(PERGUNTAS.open(encoding="utf-8"), delimiter=";"))

    sem_vigencia = "9999-12-31"   # ablação: tudo que ja vigorou ou vigora (troca a data por uma 'universal')
    docs_todos = [d.model_copy(update={"vigencia_inicio": "0000-01-01", "vigencia_fim": None}) for d in docs]
    central_sem_vig = PoliticaCentral(docs_todos, trechos, criar_embedding(cfg))

    def acertos(fonte, usar_data: bool) -> dict:
        por_k = {k: 0 for k in KS}
        erros = []
        for q in perguntas:
            data = q["data_referencia"] if usar_data else sem_vigencia
            achados = fonte.buscar_em_tudo(q["pergunta"], data, max(KS))
            resp = q["resposta_referencia"].lower()
            pos = next((i for i, t in enumerate(achados) if resp in t.texto.lower()), None)
            for k in KS:
                por_k[k] += pos is not None and pos < k
            if pos is None or pos >= 5:
                erros.append({"id": q["id"], "pergunta": q["pergunta"], "resposta": q["resposta_referencia"],
                              "top3": [t.id for t in achados[:3]]})
        return {"acertos": {f"@{k}": por_k[k] for k in KS}, "total": len(perguntas), "fora_do_top5": erros}

    resultado = {"provedor": cfg.llm_provider, "embedding": cfg.embedding_model, "trechos": len(trechos),
                 "documentos_curados": len(docs),
                 "curadoria_e_vigencia": acertos(central, True),
                 "curadoria_sem_vigencia": acertos(central_sem_vig, False)}
    saida = Path(__file__).with_name("resultados")
    saida.mkdir(exist_ok=True)
    (saida / f"recuperacao_{cfg.llm_provider}.json").write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    for nome in ("curadoria_e_vigencia", "curadoria_sem_vigencia"):
        print(f"{cfg.llm_provider:9} {nome:24} {resultado[nome]['acertos']} de {len(perguntas)}")


if __name__ == "__main__":
    main()
