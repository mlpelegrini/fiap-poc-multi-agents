import pytest
from pydantic import ValidationError

from src.domain.area import Area
from src.domain.models import Evidence
from src.domain.parecer import Parecer
from src.domain.resposta import Desfecho, RespostaUsuario, desfecho_para, vazamentos_na_mensagem
from src.domain.status import TicketStatus as S


def resp(status=S.AGUARDANDO_CLIENTE, desfecho=Desfecho.INSTRUCOES, mensagem="Precisamos de mais dados.",
         passos=("Envie o numero do pedido",)):
    return RespostaUsuario(status=status, desfecho=desfecho, mensagem=mensagem,
                           proximos_passos=list(passos), avisos=[], fontes=[])


def test_cada_status_final_mapeia_para_exatamente_um_dos_tres_desfechos():
    assert desfecho_para(S.RESOLVIDO) is Desfecho.SOLUCAO
    assert desfecho_para(S.AGUARDANDO_CLIENTE) is Desfecho.INSTRUCOES
    for s in (S.IMPOSSIVEL, S.ESCALADO_HUMANO, S.ERRO):
        assert desfecho_para(s) is Desfecho.IMPOSSIBILIDADE
    with pytest.raises(ValueError):
        desfecho_para(S.EM_ANALISE)


def test_resposta_exige_desfecho_coerente_com_o_status():
    with pytest.raises(ValidationError, match="desfecho"):
        resp(status=S.RESOLVIDO, desfecho=Desfecho.INSTRUCOES)


def test_resposta_exige_mensagem_e_proximo_passo_quando_nao_resolvida():
    with pytest.raises(ValidationError):
        resp(mensagem="   ")
    with pytest.raises(ValidationError, match="proximo"):
        resp(passos=())
    with pytest.raises(ValidationError, match="proximo"):
        resp(status=S.IMPOSSIVEL, desfecho=Desfecho.IMPOSSIBILIDADE, passos=("  ",))
    assert resp(status=S.RESOLVIDO, desfecho=Desfecho.SOLUCAO, passos=()).status is S.RESOLVIDO


def _parecer():
    ev = Evidence(chunk_id="R00144", linha_csv=2, score=0.7, classe="entrega",
                  texto="encontrei um panfleto promovendo um produto cuja comercializacao nao e permitida nesta plataforma")
    return Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO, evidencias=[ev])


@pytest.mark.parametrize("msg", [
    "Segundo o caso R00144 ja visto, isso se resolve.",
    "Veja chamados-200.csv linha 2.",
    "Outro cliente disse: encontrei um panfleto promovendo um produto cuja comercializacao nao e permitida",
    "Usamos o RAG para achar casos parecidos.",
    "O subagente chamou emitir_parecer.",
])
def test_mensagem_ao_usuario_nao_pode_vazar_ids_trechos_crus_ou_jargao_interno(msg):
    assert vazamentos_na_mensagem(msg, [_parecer()])


def test_mensagem_limpa_nao_gera_vazamento():
    assert vazamentos_na_mensagem("Pedimos desculpas pelo atraso. Envie o numero do pedido.", [_parecer()]) == []
    # palavra comum parecida com 'rag' dentro de outra nao e jargao
    assert vazamentos_na_mensagem("Vamos fragmentar o envio e agradecer a paciencia.", [_parecer()]) == []


def test_repetir_palavras_do_proprio_cliente_nao_e_vazamento():
    # nome de produto com 6+ palavras aparece no chamado do cliente E no trecho recuperado
    ev = Evidence(chunk_id="R00137", linha_csv=2, score=0.7, classe="artigo_proibido",
                  texto="O vendedor usa o Jogo de tabuleiro Ilha do Tesouro para oferecer outra coisa")
    p = Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO, evidencias=[ev])
    msg = "Analisamos o seu chamado sobre o Jogo de tabuleiro Ilha do Tesouro."
    assert vazamentos_na_mensagem(msg, [p])                                   # sem contexto do cliente: flagra
    assert vazamentos_na_mensagem(msg, [p], texto_do_cliente="Jogo de tabuleiro Ilha do Tesouro") == []


def test_copiar_o_trecho_do_caso_continua_vazamento_mesmo_com_palavras_em_comum_com_o_cliente():
    ev = Evidence(chunk_id="R00137", linha_csv=2, score=0.7, classe="artigo_proibido",
                  texto="O vendedor usa o Jogo de tabuleiro Ilha do Tesouro para oferecer outra coisa")
    p = Parecer(area=Area.ENTREGA, conclusao="c", status_sugerido=S.RESOLVIDO, evidencias=[ev])
    msg = "Outro cliente disse que o vendedor usa o Jogo de tabuleiro Ilha do Tesouro para oferecer outra coisa."
    assert vazamentos_na_mensagem(msg, [p], texto_do_cliente="Jogo de tabuleiro Ilha do Tesouro")
