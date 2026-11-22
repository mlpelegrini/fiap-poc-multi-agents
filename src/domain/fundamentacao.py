"""Fundamentacao de numeros: barra prazos, valores e datas inventados pelo modelo.

Limite assumido: so detecta numeros (2+ digitos). Uma promessa sem numero ("reembolsaremos") nao e
detectada aqui; para isso ha a regra do prompt e a revisao do operador.
"""
import re

_NUMERO = re.compile(r"\d{2,}")


def numeros_nao_fundamentados(texto: str, fontes: list[str]) -> list[str]:
    conhecidos = {n for f in fontes for n in _NUMERO.findall(f)}
    vistos: list[str] = []
    for n in _NUMERO.findall(texto):
        if n not in conhecidos and n not in vistos:
            vistos.append(n)
    return vistos


# Prazo ou valor: numero (inclusive de 1 digito, ex.: "7 dias") com unidade de tempo, percentual ou moeda.
_PRAZO_OU_VALOR = re.compile(
    r"R\$\s*(\d[\d.]*(?:,\d+)?)"
    r"|(\d+(?:[.,]\d+)?)\s*(?:dias?|horas?|semanas?|mes(?:es)?|m[eê]s|anos?|%|por\s+cento|reais)(?!\w)",
    re.IGNORECASE)
# Inteiro com separador de milhar e decimais ('2.000,00') OU forma simples ('7', '81,53'): o mesmo valor pode
# aparecer nos dois formatos, e quebrar '2.000,00' em '2.000' e '00' fazia valor da politica parecer inventado.
_NUMERO_QUALQUER = re.compile(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?")


def prazos_nao_fundamentados(texto: str, fontes: list[str]) -> list[str]:
    """Prazos e valores do texto que nao aparecem em nenhuma fonte (regras citadas, dados do chamado).
    Quantidades soltas ("2 fotos") nao contam: so numero com unidade de prazo, percentual ou moeda."""
    conhecidos = {n for f in fontes for n in _NUMERO_QUALQUER.findall(f)}
    vistos: list[str] = []
    for m in _PRAZO_OU_VALOR.finditer(texto):
        n = m.group(1) or m.group(2)
        if n not in conhecidos and n not in vistos:
            vistos.append(n)
    return vistos
