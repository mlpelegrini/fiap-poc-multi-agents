"""Dominio da fase 2: pedido, atendimento, mensagens, acoes do operador e isolamento por cliente."""
import pytest
from pydantic import ValidationError

from src.domain.atendimento import (
    AcaoOperador,
    Atendimento,
    Autor,
    Mensagem,
    Modo,
    Pedido,
    StatusPedido,
    TipoAcao,
    TransicaoInvalida,
    relato_do_cliente,
)
from src.domain.atendimento import StatusAtendimento as SA


def pedido(cliente="C1", **kw):
    base = dict(id="PED-1", cliente_id=cliente, produto="Mouse", valor_centavos=8153, data_compra="2026-06-26",
                status=StatusPedido.ENTREGUE, vendedor="Loja X", tipo_vendedor="vendedor")
    return Pedido(**{**base, **kw})


def atend(status=SA.ABERTO, **kw):
    base = dict(id="QC-20261102-AAAAAA", cliente_id="C1", pedido_id="PED-1", status=status)
    return Atendimento(**{**base, **kw})


def test_status_do_pedido_so_tem_dois_valores():
    assert {s.value for s in StatusPedido} == {"ENTREGUE", "AGUARDANDO_ENTREGA"}


def test_pedido_pertence_somente_ao_cliente_dono():
    p = pedido("C1")
    assert p.pertence_a("C1") and not p.pertence_a("C2")


def test_pedido_e_imutavel():
    with pytest.raises(ValidationError):
        pedido().status = StatusPedido.AGUARDANDO_ENTREGA


@pytest.mark.parametrize("de,para", [
    (SA.ABERTO, SA.EM_PROCESSAMENTO), (SA.EM_PROCESSAMENTO, SA.RESPONDIDO),
    (SA.EM_PROCESSAMENTO, SA.AGUARDANDO_OPERADOR), (SA.AGUARDANDO_OPERADOR, SA.RESPONDIDO),
    (SA.AGUARDANDO_OPERADOR, SA.EM_PROCESSAMENTO), (SA.RESPONDIDO, SA.EM_PROCESSAMENTO),
    (SA.ENCERRADO, SA.ABERTO), (SA.ABERTO, SA.ENCERRADO), (SA.RESPONDIDO, SA.ENCERRADO),
    (SA.AGUARDANDO_OPERADOR, SA.ENCERRADO), (SA.EM_PROCESSAMENTO, SA.ENCERRADO)])
def test_transicoes_permitidas_incrementam_a_versao(de, para):
    a = atend(de)
    b = a.transitar(para)
    assert b.status is para and b.versao == a.versao + 1 and a.status is de   # nao muta o original


@pytest.mark.parametrize("de,para", [
    (SA.ABERTO, SA.RESPONDIDO), (SA.ABERTO, SA.AGUARDANDO_OPERADOR), (SA.RESPONDIDO, SA.AGUARDANDO_OPERADOR),
    (SA.ENCERRADO, SA.RESPONDIDO), (SA.ENCERRADO, SA.EM_PROCESSAMENTO), (SA.ABERTO, SA.ABERTO),
    (SA.AGUARDANDO_OPERADOR, SA.ABERTO)])
def test_transicoes_invalidas_sao_recusadas_com_mensagem(de, para):
    with pytest.raises(TransicaoInvalida, match=de.value):
        atend(de).transitar(para)


def test_assumir_e_devolver_alteram_o_modo_e_a_versao_sem_mudar_o_status():
    a = atend(SA.AGUARDANDO_OPERADOR)
    b = a.assumir("op1")
    assert b.modo is Modo.OPERADOR and b.operador_id == "op1" and b.status is a.status and b.versao == a.versao + 1
    c = b.devolver_ao_sistema()
    assert c.modo is Modo.AUTOMATICO and c.operador_id is None and c.versao == b.versao + 1


def test_nao_assume_atendimento_encerrado():
    with pytest.raises(TransicaoInvalida):
        atend(SA.ENCERRADO).assumir("op1")


def test_mensagem_exige_texto_e_autor_valido():
    with pytest.raises(ValidationError):
        Mensagem(atendimento_id="A", autor=Autor.CLIENTE, texto="   ")
    with pytest.raises(ValidationError):
        Mensagem(atendimento_id="A", autor="robo", texto="oi")


def test_relato_e_a_concatenacao_literal_das_mensagens_do_cliente_apenas():
    ms = [Mensagem(atendimento_id="A", autor=Autor.CLIENTE, texto="Meu mouse quebrou."),
          Mensagem(atendimento_id="A", autor=Autor.ATENDIMENTO, texto="Qual o defeito?"),
          Mensagem(atendimento_id="A", autor=Autor.OPERADOR, texto="Nota interna"),
          Mensagem(atendimento_id="A", autor=Autor.CLIENTE, texto="O botao nao clica.")]
    assert relato_do_cliente(ms) == "Meu mouse quebrou.\nO botao nao clica."


def test_relato_sem_mensagens_do_cliente_e_vazio():
    assert relato_do_cliente([]) == ""


def test_acao_editar_exige_original_e_editado_e_justificativa():
    ok = AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.EDITAR, justificativa="tom",
                      original={"mensagem": "x"}, editado={"mensagem": "y"})
    assert ok.original == {"mensagem": "x"}
    with pytest.raises(ValidationError):
        AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.EDITAR, justificativa="tom",
                     editado={"mensagem": "y"})
    with pytest.raises(ValidationError):
        AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.APROVAR, justificativa="  ")


def test_acao_nao_editar_nao_aceita_versao_editada():
    with pytest.raises(ValidationError):
        AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.APROVAR, justificativa="ok",
                     editado={"mensagem": "y"})


def test_rejeitar_exige_orientacao_nao_vazia():
    with pytest.raises(ValidationError):
        AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.REJEITAR, justificativa="ruim")
    ok = AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.REJEITAR, justificativa="ruim",
                      orientacao="Pergunte o numero do lote.")
    assert ok.orientacao


def test_acao_e_imutavel():
    a = AcaoOperador(atendimento_id="A", operador="op1", tipo=TipoAcao.ENCERRAR, justificativa="resolvido")
    with pytest.raises(ValidationError):
        a.justificativa = "outra"
