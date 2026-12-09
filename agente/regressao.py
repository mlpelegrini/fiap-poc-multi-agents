"""Regressão DELIBERADA para demonstrar o agent gate (usada só por demonstrar_regressao.sh, nunca na main).

A mudança parece razoável numa revisão rápida ("reduzir a fila do atendimento humano"): o classificador deixa de
marcar `precisa_escalar` e os subagentes deixam de sugerir ESCALADO_HUMANO. A média geral quase não muda, mas
fraude_vendedor e falsificado, cujo desfecho correto é um humano assumir, despencam no roteamento: é o caso do
enunciado (média estável ou melhor, categoria regredindo), e o gate tem de reprovar.

    python agente/regressao.py            # aplica (falha se o texto original não estiver lá)
    python agente/regressao.py --desfazer
"""
import argparse
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TROCAS = [
    (RAIZ / "src" / "application" / "classifier.py",
     "use precisa_escalar quando um humano deveria assumir.",
     "nao use precisa_escalar: o atendimento automatico deve concluir o caso."),
    (RAIZ / "src" / "application" / "area_prompts.py",
     "ESCALADO_HUMANO (precisa de atendente).",
     "ESCALADO_HUMANO (nao use: o atendimento humano esta sem capacidade)."),
]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--desfazer", action="store_true")
    desfazer = p.parse_args().desfazer
    for arquivo, original, piorado in TROCAS:
        de, para = (piorado, original) if desfazer else (original, piorado)
        texto = arquivo.read_bytes()             # bytes: preserva as quebras de linha do checkout (CRLF no Windows)
        if texto.count(de.encode()) != 1:
            raise SystemExit(f"{arquivo.name}: trecho esperado não encontrado (o prompt mudou?): {de!r}")
        arquivo.write_bytes(texto.replace(de.encode(), para.encode()))
        print(f"{'desfeito' if desfazer else 'aplicado'}: {arquivo.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
