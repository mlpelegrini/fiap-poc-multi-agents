"""Nome usado pelo template `aie-devops-labs` (`agente/atendimento.py`, `atender(chamado)`): reexporta o agente do
projeto (agente/atender.py) com as chaves que o template espera, além das do contrato completo.

    python agente/atendimento.py "Meu pedido está atrasado"
"""
import json
import sys
from typing import Any

import atender as _agente

CATEGORIAS = _agente.CATEGORIAS


def atender(chamado: str) -> dict[str, Any]:
    r = _agente.atender(chamado)
    politica = next((f for f in r["fontes"] if "#" in f), None)   # trecho de política citado (doc#seção)
    v = r["versoes"]
    return {**r,
            "documento": politica.split("#", 1)[0] if politica else None,
            "prompt_versao": v.get("prompts", "codigo"),
            "modelo": f"{v.get('provedor')}:{v.get('modelo')}"}


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(atender(" ".join(sys.argv[1:]) or "Meu pedido está atrasado"), ensure_ascii=False, indent=2))
