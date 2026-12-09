"""Smoke do contrato atender() com um modelo local (Ollama no runner do CI): barato, sem segredo, roda em todo PR.

Verifica a ESTEIRA e o CONTRATO, não a qualidade: o sistema inteiro sobe (indexação dos 200 chamados e da central
com embeddings reais, classificador, subagentes, compositor) e cada chamada devolve o dicionário do contrato com
tipos e valores válidos. `ERRO` é um resultado válido aqui: um modelo de 3B costuma errar as tools estritas, e o
sistema deve responder com pendência honesta, nunca quebrar. A qualidade é medida pelo agent gate, com o provedor
e o modelo de produção (docs/agent-gate.md explica por quê).

    python agente/smoke_atender.py
"""
import sys
import time

import atender
from src.domain.status import TicketStatus

# um caso só: em CPU, cada chamada do subagente leva minutos; o fluxo inteiro já passa por todas as peças
CASOS = [("Meu pedido está atrasado há 10 dias e o rastreio não atualiza.", "entrega")]
CHAVES = {"resposta": str, "categoria": str, "status": str, "areas": list, "proximos_passos": list, "avisos": list,
          "fontes": list, "chamado_id": str, "execucao": str, "versoes": dict}


def problemas_do_contrato(r: dict) -> list[str]:
    erros = [f"chave {k} ausente ou não é {t.__name__}" for k, t in CHAVES.items() if not isinstance(r.get(k), t)]
    if not erros:
        if r["status"] not in {s.value for s in TicketStatus}:
            erros.append(f"status desconhecido: {r['status']}")
        if r["categoria"] not in atender.CATEGORIAS:
            erros.append(f"categoria fora das classes: {r['categoria']}")
        if not r["resposta"].strip():
            erros.append("resposta vazia (nem a pendência honesta foi escrita)")
    return erros


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    falhas = 0
    for texto, categoria in CASOS:
        inicio = time.monotonic()
        r = atender.atender(texto, categoria)
        erros = problemas_do_contrato(r)
        falhas += bool(erros)
        print(f"[{'ok' if not erros else 'FALHOU'}] {time.monotonic() - inicio:5.1f}s status={r.get('status')} "
              f"categoria={r.get('categoria')} areas={r.get('areas')} versoes={r.get('versoes')}")
        for e in erros:
            print(f"    - {e}")
    print(f"\n{len(CASOS) - falhas}/{len(CASOS)} respostas dentro do contrato.")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
