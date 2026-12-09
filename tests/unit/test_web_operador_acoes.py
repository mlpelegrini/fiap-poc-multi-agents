"""Decisoes do operador pela web (HITL), com o cliente acompanhando o MESMO atendimento em outra sessao."""
import html

import pytest
from fastapi.testclient import TestClient

from src.application.agente_atendimento import AgenteFalhou, ResultadoTurno
from src.domain.atendimento import EstadoProposta
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import ConflitoDeVersao
from tests.fakes.servico import servico_fake
from tests.unit.test_enviar_mensagem import AgenteFake
from tests.unit.test_web_cliente import H, resposta_com_desfecho
from tests.unit.test_web_operador import app_de, conversa_pausada

LOGIN = {"usuario": "maria", "senha": "senha-forte-123"}


@pytest.fixture
def s():
    return servico_fake(resposta_com_desfecho())


def par(s):
    """(cliente C1, operador) sobre a MESMA aplicacao e o mesmo servico."""
    app = app_de(s)
    cli = TestClient(app, base_url="http://localhost", follow_redirects=False)
    cli.post("/help/entrar", data={"cliente_id": "C1"}, headers=H)
    op = TestClient(app, base_url="http://localhost", follow_redirects=False)
    assert op.post("/operador/entrar", data=LOGIN, headers=H).status_code == 303
    return cli, op


def acao(op, aid, nome, **campos):
    return op.post(f"/operador/atendimentos/{aid}/acoes/{nome}", data=campos, headers={**H, "HX-Request": "true"})


def conversa_do_cliente(cli, aid):
    return cli.get(f"/help/atendimentos/{aid}/conversa").text


def estados(s, aid):
    return [p.estado for p in s.repos.atendimentos._props if p.atendimento_id == aid]


# ---------- formularios conforme o estado ----------
def test_painel_oferece_so_as_acoes_validas_para_o_estado(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    t = op.get(f"/operador/atendimentos/{aid}/painel").text
    for presente in ("/acoes/aprovar", "/acoes/editar", "/acoes/rejeitar", "/acoes/assumir", "/acoes/encerrar"):
        assert presente in t, presente
    for ausente in ("/acoes/responder", "/acoes/devolver"):
        assert ausente not in t, ausente
    assert 'id="erro-acao"' in t and "Precisamos de uma foto" not in t.split("t-editar")[0]    # base de edicao vem da proposta


def test_depois_de_assumir_aparecem_responder_e_devolver_e_some_assumir(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    assert acao(op, aid, "assumir", justificativa="vou ligar").status_code == 200
    t = op.get(f"/operador/atendimentos/{aid}/painel").text
    assert "/acoes/responder" in t and "/acoes/devolver" in t and "/acoes/assumir" not in t


# ---------- aprovar / editar ----------
def test_aprovar_entrega_ao_cliente_a_resposta_original_com_as_lacunas(s):
    aid = conversa_pausada(s)
    cli, op = par(s)
    assert "análise por um atendente humano" in conversa_do_cliente(cli, aid)
    r = acao(op, aid, "aprovar", justificativa="Coerente com o relato")
    assert r.status_code == 200 and "<html" not in r.text
    t = conversa_do_cliente(cli, aid)
    assert "RASCUNHO-DO-FLUXO" in t and "Aviso honesto" in t and "Enviar foto" in t and "O que precisamos de você" in t
    assert "Atendimento virtual" in t and "análise por um atendente humano" not in t
    assert s.repos.atendimentos.obter(aid).status is SA.RESPONDIDO and estados(s, aid) == [EstadoProposta.APROVADA]
    painel = op.get(f"/operador/atendimentos/{aid}/painel").text
    assert "APROVAR" in painel and "Coerente com o relato" in painel and "Nenhuma proposta pendente" in painel


def test_editar_envia_o_texto_do_operador_preserva_original_e_avisos(s):
    aid = conversa_pausada(s)
    cli, op = par(s)
    r = acao(op, aid, "editar", justificativa="Mais claro", texto="Pode enviar uma foto nitida do defeito?")
    assert r.status_code == 200
    t = conversa_do_cliente(cli, aid)
    assert "Atendente humano" in t and "Pode enviar uma foto nitida do defeito?" in t
    assert "Aviso honesto" in t and "RASCUNHO-DO-FLUXO" not in t                       # lacuna segue; texto original nao foi enviado  # noqa: E501
    painel = op.get(f"/operador/atendimentos/{aid}/painel").text
    assert "Original e versão editada" in painel and "RASCUNHO-DO-FLUXO" in html.unescape(painel)
    assert estados(s, aid) == [EstadoProposta.EDITADA]


# ---------- rejeitar ----------
def test_rejeitar_reanalisa_e_a_nova_proposta_volta_so_ao_operador(s):
    aid = conversa_pausada(s)
    cli, op = par(s)

    def reanalise(ctx):
        assert ctx.orientacao_operador == "ORIENTACAO-INTERNA"
        p = {"resposta": {"status": "AGUARDANDO_CLIENTE", "desfecho": "INSTRUCOES", "mensagem": "Texto reanalisado.",
                          "proximos_passos": [], "avisos": []}, "status": "AGUARDANDO_CLIENTE", "areas": ["defeito"],
             "motivos": ["reanalise_pedida_pelo_operador"], "reanalise": True}
        return ResultadoTurno(proposta=p, motivos_pausa=p["motivos"])
    s.acoes._agente = AgenteFake(reanalise=reanalise)
    r = acao(op, aid, "rejeitar", justificativa="JUSTIFICATIVA-INTERNA", orientacao="ORIENTACAO-INTERNA")
    assert r.status_code == 200 and "Texto reanalisado." in r.text and "reanalise_pedida_pelo_operador" in r.text
    t = conversa_do_cliente(cli, aid)
    for proibido in ("Texto reanalisado.", "ORIENTACAO-INTERNA", "JUSTIFICATIVA-INTERNA"):
        assert proibido not in t
    assert "análise por um atendente humano" in t
    assert estados(s, aid) == [EstadoProposta.REJEITADA, EstadoProposta.PENDENTE]


def test_falha_na_reanalise_aparece_para_o_operador_sem_travar(s):
    aid = conversa_pausada(s)
    _, op = par(s)

    def quebra(ctx):
        raise AgenteFalhou("LLM fora do ar")
    s.acoes._agente = AgenteFake(reanalise=quebra)
    r = acao(op, aid, "rejeitar", justificativa="j", orientacao="o")
    assert r.status_code == 200 and "LLM fora do ar" in r.text
    assert s.repos.atendimentos.obter(aid).status is SA.AGUARDANDO_OPERADOR


# ---------- atendimento manual ----------
def test_assumir_responder_devolver_e_o_cliente_ve_o_atendente_humano(s):
    aid = conversa_pausada(s)
    cli, op = par(s)
    acao(op, aid, "assumir", justificativa="Vou ligar")
    r = acao(op, aid, "responder", texto="Ola, sou a Maria. Pode me enviar a foto?", justificativa="")
    assert r.status_code == 200
    t = conversa_do_cliente(cli, aid)
    assert "Atendente humano" in t and "Ola, sou a Maria. Pode me enviar a foto?" in t
    assert acao(op, aid, "devolver", justificativa="Caso encaminhado").status_code == 200
    ult = s.repos.atendimentos.obter(aid)
    assert ult.modo.value == "AUTOMATICO" and ult.operador_id is None and ult.status is SA.RESPONDIDO
    assert estados(s, aid) == [EstadoProposta.SUBSTITUIDA]


def test_encerrar_e_o_cliente_pode_reabrir(s):
    aid = conversa_pausada(s)
    cli, op = par(s)
    assert acao(op, aid, "encerrar", justificativa="Resolvido por telefone").status_code == 200
    assert "Esta conversa foi encerrada" in conversa_do_cliente(cli, aid)
    assert cli.post(f"/help/atendimentos/{aid}/reabrir", headers=H).status_code in (200, 303)
    assert s.repos.atendimentos.obter(aid).status is SA.ABERTO


# ---------- erros e seguranca ----------
def test_sem_justificativa_e_409_com_mensagem_no_lugar_certo_e_nada_muda(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    r = acao(op, aid, "aprovar", justificativa="  ")
    assert r.status_code == 409 and "justificativa é obrigatória" in r.text and r.headers["hx-retarget"] == "#erro-acao"
    assert s.repos.atendimentos.obter(aid).status is SA.AGUARDANDO_OPERADOR and not s.repos.atendimentos.acoes(aid)


def test_acao_fora_do_estado_e_409(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    acao(op, aid, "aprovar", justificativa="ok")
    r = acao(op, aid, "aprovar", justificativa="ok de novo")
    assert r.status_code == 409 and "AGUARDANDO_OPERADOR" in r.text
    assert len(s.repos.atendimentos.acoes(aid)) == 1


def test_conflito_de_versao_vira_409_amigavel(s):
    aid = conversa_pausada(s)
    _, op = par(s)

    def conflito(*a, **k):
        raise ConflitoDeVersao(aid)
    s.acoes.aprovar = conflito
    r = acao(op, aid, "aprovar", justificativa="ok")
    assert r.status_code == 409 and "alterado" in r.text


def test_acoes_exigem_a_sessao_do_operador_e_origin(s):
    aid = conversa_pausada(s)
    app = app_de(s)
    sem = TestClient(app, base_url="http://localhost", follow_redirects=False)
    r = sem.post(f"/operador/atendimentos/{aid}/acoes/aprovar", data={"justificativa": "x"}, headers=H)
    assert r.status_code == 401                                                       # POST sem sessao
    cli, op = par(s)
    r = cli.post(f"/operador/atendimentos/{aid}/acoes/aprovar", data={"justificativa": "x"}, headers=H)
    assert r.status_code == 401                                                       # sessao de cliente nao serve
    r = op.post(f"/operador/atendimentos/{aid}/acoes/aprovar", data={"justificativa": "x"})
    assert r.status_code == 403                                                       # sem Origin
    assert s.repos.atendimentos.obter(aid).status is SA.AGUARDANDO_OPERADOR


def test_acao_desconhecida_e_atendimento_inexistente_sao_404(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    assert acao(op, aid, "apagar-tudo", justificativa="x").status_code == 404
    assert acao(op, "QC-NAO-EXISTE", "assumir", justificativa="x").status_code == 404


def test_post_sem_htmx_redireciona_para_o_detalhe(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    r = op.post(f"/operador/atendimentos/{aid}/acoes/assumir", data={"justificativa": "x"}, headers=H)
    assert r.status_code == 303 and r.headers["location"] == f"/operador/atendimentos/{aid}"


def test_justificativa_hostil_e_escapada_e_o_cliente_nunca_a_ve(s):
    aid = conversa_pausada(s)
    cli, op = par(s)
    acao(op, aid, "aprovar", justificativa="<script>alert('j')</script> JUSTIFICATIVA-INTERNA")
    painel = op.get(f"/operador/atendimentos/{aid}/painel").text
    assert "<script>alert('j')</script>" not in painel and "&lt;script&gt;" in painel
    t = conversa_do_cliente(cli, aid) + cli.get(f"/help?atendimento={aid}").text
    assert "JUSTIFICATIVA-INTERNA" not in t and "aprovad" not in t.lower().replace("aprovado", "")


def test_diagrama_e_timeline_mostram_a_acao_do_operador(s):
    aid = conversa_pausada(s)
    _, op = par(s)
    acao(op, aid, "aprovar", justificativa="Coerente")
    t = html.unescape(op.get(f"/operador/atendimentos/{aid}/painel").text)
    assert "Op->>Atend: APROVAR (maria): Coerente" in t and "Ação do operador" in t and "operador:maria" in t
