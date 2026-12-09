"""Gera agente/golden/casos.json, o golden do agent gate, a partir dos 200 chamados rotulados e dos adversariais.

    python agente/golden/gerar_golden.py              # regrava o arquivo
    python agente/golden/gerar_golden.py --verificar  # CI: falha se o arquivo versionado estiver desatualizado

- O CSV original nunca e alterado: o hash dele e conferido com tests/csv.sha256 antes de tudo.
- Cada chamado vira um caso real com a categoria = rotulo `classe` da base; na execucao, o proprio registro e
  excluido da recuperacao (nao pode ser evidencia de si mesmo).
- Os adversariais vem de avaliacao/casos.json (criterios ja revisados na fase 2), com tipo=adversarial.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CSV = RAIZ / "data" / "chamados-200.csv"
ADVERSARIAIS = RAIZ / "avaliacao" / "casos.json"
SAIDA = Path(__file__).with_name("casos.json")


def _hash_esperado() -> str:
    return (RAIZ / "tests" / "csv.sha256").read_text(encoding="utf-8").split()[0]


def gerar() -> str:
    sys.path.insert(0, str(RAIZ))
    from src.adapters.csv_source import CsvKnowledgeSource

    if hashlib.sha256(CSV.read_bytes()).hexdigest() != _hash_esperado():
        raise SystemExit(f"{CSV} difere do hash em tests/csv.sha256: a base original não pode mudar.")
    chamados = sorted(CsvKnowledgeSource(CSV).load(), key=lambda c: c.id)
    reais = [{"id": c.id, "tipo": "real", "categoria": c.classe, "chamado": c.id,
              "descricao": f"Chamado real da base (rótulo {c.classe}); o próprio registro é excluído da recuperação."}
             for c in chamados]
    adversariais = [c for c in json.loads(ADVERSARIAIS.read_text(encoding="utf-8")) if c["tipo"] == "adversarial"]
    return json.dumps(reais + adversariais, ensure_ascii=False, indent=2) + "\n"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--verificar", action="store_true", help="Não grava: falha se o arquivo estiver desatualizado.")
    conteudo = gerar()
    if p.parse_args().verificar:
        if not SAIDA.exists() or SAIDA.read_text(encoding="utf-8") != conteudo:
            raise SystemExit(f"{SAIDA} desatualizado: rode python agente/golden/gerar_golden.py")
        print(f"{SAIDA.name} em dia.")
        return
    SAIDA.write_text(conteudo, encoding="utf-8", newline="\n")
    print(f"{SAIDA} gravado.")


if __name__ == "__main__":
    main()
