"""Sessao assinada: integridade, validade e separacao de finalidades."""
import pytest

from src.adapters.web.sessao import Assinador

SEG = "segredo-de-teste-123456"


def test_ida_e_volta():
    a = Assinador(SEG, "cliente")
    assert a.verificar(a.assinar("C1", 60)) == "C1"


def test_adulteracao_do_corpo_ou_da_assinatura_invalida():
    a = Assinador(SEG, "cliente")
    corpo, mac = a.assinar("C1", 60).split(".")
    outro_corpo = Assinador(SEG, "cliente").assinar("C2", 60).split(".")[0]
    assert a.verificar(f"{outro_corpo}.{mac}") is None
    assert a.verificar(f"{corpo}.{mac[:-2]}xx") is None
    assert a.verificar(corpo) is None and a.verificar("") is None and a.verificar(None) is None and a.verificar("a.b.c") is None


def test_expira():
    a = Assinador(SEG, "cliente")
    v = a.assinar("C1", 60, agora=1000.0)
    assert a.verificar(v, agora=1059.0) == "C1" and a.verificar(v, agora=1061.0) is None


def test_outra_chave_ou_outra_finalidade_nao_valida():
    v = Assinador(SEG, "cliente").assinar("C1", 60)
    assert Assinador("outro-segredo-1234567", "cliente").verificar(v) is None
    assert Assinador(SEG, "operador").verificar(v) is None


def test_segredo_curto_e_recusado():
    with pytest.raises(ValueError):
        Assinador("curto", "cliente")


def test_lixo_nao_levanta_excecao():
    a = Assinador(SEG, "cliente")
    assert a.verificar("%%%.%%%") is None
