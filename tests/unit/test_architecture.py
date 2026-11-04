"""M0: fronteiras hexagonais verificadas por analise estatica de imports (sem rede)."""
import ast
import importlib
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src"
LAYERS = ["domain", "ports", "application", "adapters"]
FORBIDDEN = {
    "domain": ["src.application", "src.ports", "src.adapters", "src.bootstrap"],
    "ports": ["src.adapters", "src.bootstrap"],
    "application": ["src.adapters", "src.bootstrap"],
}


@pytest.mark.parametrize("layer", LAYERS)
def test_camada_existe_como_pacote(layer):
    assert (SRC / layer / "__init__.py").is_file()


def test_bootstrap_importavel():
    assert importlib.import_module("src.bootstrap")


@pytest.mark.parametrize("layer", FORBIDDEN)
def test_dependencias_apontam_para_dentro(layer):
    violations = []
    for py in (SRC / layer).rglob("*.py"):
        for node in ast.walk(ast.parse(py.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            violations += [(py.name, n) for n in names
                           if any(n == f or n.startswith(f + ".") for f in FORBIDDEN[layer])]
    assert not violations, violations
