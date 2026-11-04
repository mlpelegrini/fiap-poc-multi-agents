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
