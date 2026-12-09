"""Contrato do agente para a esteira (Aula 6): `atender(texto, categoria) -> {"resposta": ..., "categoria": ...}`.

Fachada fina sobre o sistema multiagente do projeto (src/): classificador com function calling -> subagentes de
área com RAG -> compositor. Não tem lógica própria; o dicionário é montado por src/adapters/atender.py, o mesmo
usado pela rota /api/atender. Além das duas chaves do template, devolve status, áreas acionadas, próximos
passos, avisos (lacunas), fontes, id da execução no trace e as versões ativas (provedor e modelos).

    python agente/atender.py "Meu pedido não chegou" --categoria entrega

Configuração pelo ambiente ou .env, como o resto do projeto (LLM_PROVIDER, modelos, chaves ou federação). A
primeira chamada indexa a base (embeddings dos 200 chamados e da central de documentos); as seguintes reusam.
"""
import argparse
import json
import sys
from functools import cache
from pathlib import Path
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:                     # `python agente/atender.py` a partir de qualquer pasta
    sys.path.insert(0, str(RAIZ))

from src.adapters import atender as contrato  # noqa: E402
from src.bootstrap import Config, carregar_ambiente, criar_sistema, resolver_provedor, versoes_ativas  # noqa: E402
from src.domain.errors import ConfigurationError  # noqa: E402

CATEGORIAS = ["entrega", "divergente_defeito", "fraude_vendedor", "falsificado", "artigo_proibido",
              "devolucao_ressarcimento", "outros"]


def _sem_menu(opcoes: list[str]) -> str:
    raise ConfigurationError(f"há chaves de {', '.join(opcoes)}: defina LLM_PROVIDER (sem menu interativo aqui)")


@cache
def _sistema() -> tuple[Any, dict[str, str]]:
    config = Config.from_env(resolver_provedor(carregar_ambiente(), _sem_menu))
    return criar_sistema(config).handler, versoes_ativas(config)


def atender(texto: str, categoria: str | None = None) -> dict[str, Any]:
    """Analisa um chamado com o fluxo completo. `categoria` é a que o cliente informou (opcional, tratada como
    dado); a `categoria` devolvida é a que o sistema decidiu (`outros` quando não há área)."""
    handler, versoes = _sistema()
    return contrato.atender(handler, texto, categoria, versoes)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("texto", nargs="+")
    p.add_argument("--categoria", choices=CATEGORIAS)
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(atender(" ".join(a.texto), a.categoria), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
