"""Fachadas do agente para a esteira: agente/atender.py (contrato do enunciado) e agente/atendimento.py (nome do
template). Sem LLM e sem rede: o sistema montado é trocado por um handler de teste."""
import pytest

import atender
import atendimento
from tests.unit.test_atender_contrato import VERSOES, HandlerFake


@pytest.fixture
def sistema_fake(monkeypatch):
    h = HandlerFake()
    atender._sistema.cache_clear()
    monkeypatch.setattr(atender, "_sistema", lambda: (h, VERSOES))
    return h


def test_atender_do_enunciado_devolve_resposta_e_categoria(sistema_fake):
    r = atender.atender("Meu pedido não chegou", "entrega")
    assert r["resposta"] == "Envie o número do pedido." and r["categoria"] == "entrega"
    assert sistema_fake.recebidos[0].categoria_informada == "entrega"


def test_atendimento_do_template_traz_documento_versao_e_modelo(sistema_fake):
    r = atendimento.atender("Meu pedido não chegou")
    assert r["categoria"] == "entrega" and r["documento"] == "pol-ent-02"
    assert r["modelo"] == "anthropic:claude-teste" and r["prompt_versao"] == "codigo"
    assert sistema_fake.recebidos[0].categoria_informada is None


def test_sem_provedor_definido_e_duas_chaves_falha_sem_menu(monkeypatch):
    from src.domain.errors import ConfigurationError
    atender._sistema.cache_clear()
    monkeypatch.setattr(atender, "carregar_ambiente", lambda: {"OPENAI_API_KEY": "sk-o", "ANTHROPIC_API_KEY": "sk-a"})
    with pytest.raises(ConfigurationError, match="LLM_PROVIDER"):
        atender.atender("oi")
    atender._sistema.cache_clear()


def test_smoke_aceita_erro_honesto_mas_recusa_contrato_quebrado():
    import smoke_atender
    from src.adapters.atender import atender as contrato
    from src.domain.status import TicketStatus as S
    from tests.unit.test_atender_contrato import HandlerFake as H
    ok = contrato(H(status=S.ERRO, areas=()), "texto", None, VERSOES)
    assert smoke_atender.problemas_do_contrato(ok) == []
    assert smoke_atender.problemas_do_contrato({**ok, "status": "INVENTADO"}) == ["status desconhecido: INVENTADO"]
    assert smoke_atender.problemas_do_contrato({**ok, "resposta": " "})
    assert "chave areas ausente ou não é list" in smoke_atender.problemas_do_contrato({**ok, "areas": None})
