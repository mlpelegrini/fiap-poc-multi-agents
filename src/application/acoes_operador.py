"""Human in the loop: o que o operador decide sobre um atendimento.

Regras que valem para TODAS as acoes:
- justificativa obrigatoria; sem ela (ou fora do estado valido) NADA e gravado (`AcaoNaoPermitida`);
- o ponto de decisao e a gravacao otimista do atendimento (`salvar(novo, versao_esperada)`): se outro ator mexeu antes,
  `ConflitoDeVersao` e nada mais e escrito; so depois disso gravam-se mensagem, proposta, acao e trace;
- toda acao vai ao trace (`agente="operador:<id>"`, `etapa="acao_operador"`) e a tabela de acoes, com autor, horario e
  justificativa; editar preserva o ORIGINAL (na acao e no trace) e a proposta original nunca e alterada;
- uma lacuna do sistema nunca e apagada: os `avisos` da resposta do fluxo seguem junto da mensagem entregue/editada.

Rejeitar reexecuta o fluxo com a orientacao do operador (dado de apoio) e o resultado volta SEMPRE ao operador.
"""
import logging
import uuid
from typing import Any

from src.application.agente_atendimento import ContextoTurno, ResultadoTurno
from src.domain.atendimento import (
    AcaoOperador,
    Atendimento,
    Autor,
    EstadoProposta,
    Mensagem,
    Modo,
    Proposta,
    TipoAcao,
    TransicaoInvalida,
)
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import AcaoNaoPermitida, AtendimentoNaoEncontrado, ConflitoDeVersao, SemPropostaPendente
from src.ports.eventos import EventosPort
from src.ports.repositorios import AtendimentoRepository, ClienteRepository, PedidoRepository
from src.ports.trace import TraceEvent, TracePort

log = logging.getLogger(__name__)
MAX_TEXTO = 4000


def resposta_aprovavel(p: Proposta) -> dict[str, Any] | None:
    """Resposta que o operador pode aprovar/editar, ou None. Uma proposta de ERRO nao e aprovavel: a mensagem honesta
    de falha JA foi entregue ao cliente; o operador deve assumir, responder ou rejeitar com orientacao."""
    c = p.conteudo or {}
    r = c.get("resposta")
    if isinstance(r, dict) and c.get("status") != "ERRO" and r.get("status") != "ERRO" and not c.get("erro") \
            and str(r.get("mensagem") or "").strip():
        passos, avisos = [str(x) for x in r.get("proximos_passos") or []], [str(x) for x in r.get("avisos") or []]
        return {"texto": r["mensagem"], "original": {"mensagem": r["mensagem"], "proximos_passos": passos, "avisos": avisos},
                "meta": {"desfecho": r.get("desfecho"), "status": r.get("status"), "mensagem_do_fluxo": r["mensagem"],
                         "proximos_passos": passos, "avisos": avisos, "abertura": None, "fecho": None}}
    retida = c.get("resposta_do_agente")
    if isinstance(retida, dict) and str(retida.get("texto") or "").strip():
        return {"texto": retida["texto"], "original": {"mensagem": retida["texto"]}, "meta": retida.get("meta")}
    return None


class AcoesDoOperador:
    def __init__(self, clientes: ClienteRepository, pedidos: PedidoRepository, atendimentos: AtendimentoRepository,
                 agente: Any, trace: TracePort, eventos: EventosPort | None = None):
        self._clientes, self._pedidos, self._at, self._agente, self._trace = clientes, pedidos, atendimentos, agente, trace
        self._eventos = eventos

    # ---------- infraestrutura ----------
    def _pub(self, aid: str, tipo: str, dados: dict[str, Any]) -> None:
        if self._eventos is None:
            return
        try:
            self._eventos.publicar(aid, tipo, dados)
        except Exception as e:  # noqa: BLE001 - o estado ja esta gravado; falha de notificacao so vai ao log
            log.warning("falha ao publicar evento %s de %s: %s", tipo, aid, e)

    def _carregar(self, aid: str) -> Atendimento:
        a = self._at.obter(aid)
        if a is None:
            raise AtendimentoNaoEncontrado(f"atendimento {aid} não encontrado")
        return a

    @staticmethod
    def _acao(aid: str, operador: str, tipo: TipoAcao, justificativa: str, **kw: Any) -> AcaoOperador:
        try:
            return AcaoOperador(atendimento_id=aid, operador=operador, tipo=tipo,
                                justificativa=(justificativa or "").strip(), **kw)
        except ValueError as e:
            txt = str(e).lower()
            if "justificativa" in txt:
                raise AcaoNaoPermitida("A justificativa é obrigatória.") from e
            if "orientacao" in txt:
                raise AcaoNaoPermitida("Rejeitar exige uma orientação para a nova análise.") from e
            raise AcaoNaoPermitida(str(e)) from e

    @staticmethod
    def _exigir_aguardando(a: Atendimento, acao: str) -> None:
        if a.status is not SA.AGUARDANDO_OPERADOR:
            raise AcaoNaoPermitida(f"Só é possível {acao} com o atendimento em AGUARDANDO_OPERADOR (agora: {a.status.value}).")

    def _proposta(self, aid: str) -> Proposta:
        p = self._at.proposta_pendente(aid)
        if p is None:
            raise SemPropostaPendente("Não há proposta pendente neste atendimento.")
        return p

    @staticmethod
    def _texto_valido(texto: str) -> str:
        t = (texto or "").strip()
        if not t:
            raise AcaoNaoPermitida("O texto da mensagem não pode ser vazio.")
        if len(t) > MAX_TEXTO:
            raise AcaoNaoPermitida(f"O texto passa de {MAX_TEXTO} caracteres.")
        return t

    def _registrar(self, a: Atendimento, acao: AcaoOperador, final: Atendimento, **decisao: Any) -> None:
        self._at.registrar_acao(acao)
        self._trace.record(TraceEvent(
            execucao=f"op-{uuid.uuid4().hex[:8]}", ticket_id=a.id, agente=f"operador:{acao.operador}", etapa="acao_operador",
            status=final.status.value, decisao={"tipo": acao.tipo.value, "justificativa": acao.justificativa,
                                                "modo": final.modo.value, "operador_id": final.operador_id, **decisao}))

    def _efetivar(self, a: Atendimento, novo: Atendimento, acao: AcaoOperador, *, msg: Mensagem | None = None,
                  proposta: Proposta | None = None, estado: EstadoProposta | None = None, **decisao: Any) -> Atendimento:
        """Ponto de decisao: a gravacao otimista do atendimento. So depois dela se grava o resto."""
        self._at.salvar(novo, versao_esperada=a.versao)                    # ConflitoDeVersao: nada mais e escrito
        gravada = self._at.adicionar_mensagem(msg) if msg is not None else None
        if proposta is not None and estado is not None:
            self._at.resolver_proposta(proposta.id, estado)
        self._registrar(a, acao, novo, **decisao, **({"proposta_id": proposta.id, "proposta_estado": estado.value}
                                                      if proposta is not None and estado is not None else {}))
        if gravada is not None:
            self._pub(a.id, "mensagem", {"autor": gravada.autor.value, "mensagem_id": gravada.id})
        if proposta is not None and estado is not None:
            self._pub(a.id, "proposta", {"resolvida": estado.value})
        self._pub(a.id, "status", {"status": novo.status.value})
        return novo

    # ---------- decisao sobre a proposta retida ----------
    def aprovar(self, operador: str, atendimento_id: str, justificativa: str) -> Atendimento:
        acao = self._acao(atendimento_id, operador, TipoAcao.APROVAR, justificativa)
        a = self._carregar(atendimento_id)
        self._exigir_aguardando(a, "aprovar")
        p = self._proposta(a.id)
        r = resposta_aprovavel(p)
        if r is None:
            raise AcaoNaoPermitida("Esta proposta não tem resposta aprovável (ela já foi tratada como falha ao cliente). "
                                   "Assuma o atendimento, responda manualmente ou rejeite com orientação.")
        msg = Mensagem(atendimento_id=a.id, autor=Autor.ATENDIMENTO, texto=r["texto"], meta=r["meta"])
        return self._efetivar(a, a.transitar(SA.RESPONDIDO), acao, msg=msg, proposta=p, estado=EstadoProposta.APROVADA,
                              texto=r["texto"])

    def editar(self, operador: str, atendimento_id: str, justificativa: str, texto: str) -> Atendimento:
        t = self._texto_valido(texto)
        a = self._carregar(atendimento_id)
        self._exigir_aguardando(a, "editar")
        p = self._proposta(a.id)
        r = resposta_aprovavel(p)
        if r is None:
            raise AcaoNaoPermitida("Esta proposta não tem resposta aprovável para editar. Assuma o atendimento, "
                                   "responda manualmente ou rejeite com orientação.")
        original, editado = r["original"], {"mensagem": t}
        acao = self._acao(a.id, operador, TipoAcao.EDITAR, justificativa, original=original, editado=editado)
        meta = {**(r["meta"] or {}), "mensagem_do_fluxo": original["mensagem"], "editado_pelo_operador": True}
        msg = Mensagem(atendimento_id=a.id, autor=Autor.OPERADOR, texto=t, meta=meta)
        return self._efetivar(a, a.transitar(SA.RESPONDIDO), acao, msg=msg, proposta=p, estado=EstadoProposta.EDITADA,
                              original=original, editado=editado)

    def rejeitar(self, operador: str, atendimento_id: str, justificativa: str, orientacao: str) -> Atendimento:
        acao = self._acao(atendimento_id, operador, TipoAcao.REJEITAR, justificativa, orientacao=(orientacao or "").strip())
        a = self._carregar(atendimento_id)
        self._exigir_aguardando(a, "rejeitar")
        p = self._proposta(a.id)
        em_proc = a.transitar(SA.EM_PROCESSAMENTO)                         # reserva o atendimento durante a reanalise
        self._efetivar(a, em_proc, acao, proposta=p, estado=EstadoProposta.REJEITADA, orientacao=acao.orientacao)

        execucao = uuid.uuid4().hex
        cliente = self._clientes.obter(a.cliente_id)
        pedido = self._pedidos.obter(a.pedido_id, a.cliente_id) if a.pedido_id else None
        ctx = ContextoTurno(atendimento=em_proc, cliente=cliente, mensagens=self._at.mensagens(a.id), pedido=pedido,
                            execucao=execucao, orientacao_operador=acao.orientacao)
        erro: str | None = None
        try:
            res = self._agente.reanalisar(ctx)
        except Exception as e:  # noqa: BLE001 - nunca engolir: vira nova proposta com o erro registrado
            erro = str(e) if type(e).__name__ == "AgenteFalhou" else f"erro inesperado ({type(e).__name__}): {e}"
            res = ResultadoTurno(proposta={"erro": erro, "motivos": ["falha_na_reanalise"]}, motivos_pausa=["falha_na_reanalise"])
        conteudo = res.proposta or {"motivos": res.motivos_pausa or ["reanalise_sem_resultado"]}
        self._at.salvar_proposta(Proposta(atendimento_id=a.id, execucao=execucao, conteudo=conteudo))
        final = self._voltar_a_pausa(a.id)
        self._trace.record(TraceEvent(
            execucao=execucao, ticket_id=a.id, agente="orquestrador", etapa="turno_concluido", status=final.status.value,
            erros=[erro] if erro else [], decisao={"motivos_pausa": list(conteudo.get("motivos", [])), "resposta_entregue": False,
                                                    "reanalise": True}))
        self._pub(a.id, "proposta", {"motivos": list(conteudo.get("motivos", [])), "erro": erro})
        self._pub(a.id, "status", {"status": final.status.value})
        return final

    def _voltar_a_pausa(self, aid: str) -> Atendimento:
        for _ in range(5):
            cur = self._at.obter(aid)
            if cur.status is not SA.EM_PROCESSAMENTO:
                return cur
            try:
                novo = cur.transitar(SA.AGUARDANDO_OPERADOR)
                self._at.salvar(novo, versao_esperada=cur.versao)
                return novo
            except ConflitoDeVersao:
                continue
        return self._at.obter(aid)

    # ---------- atendimento manual ----------
    def assumir(self, operador: str, atendimento_id: str, justificativa: str) -> Atendimento:
        acao = self._acao(atendimento_id, operador, TipoAcao.ASSUMIR, justificativa)
        a = self._carregar(atendimento_id)
        if a.modo is Modo.OPERADOR:
            raise AcaoNaoPermitida(f"Este atendimento já foi assumido por {a.operador_id}.")
        try:
            novo = a.assumir(operador)
        except TransicaoInvalida as e:
            raise AcaoNaoPermitida(str(e)) from e
        return self._efetivar(a, novo, acao)

    def _exigir_dono(self, a: Atendimento, operador: str, acao: str) -> None:
        if a.modo is not Modo.OPERADOR:
            raise AcaoNaoPermitida(f"Assuma o atendimento antes de {acao}.")
        if a.operador_id != operador:
            raise AcaoNaoPermitida(f"Este atendimento foi assumido por {a.operador_id}; só ele pode {acao}.")

    def responder(self, operador: str, atendimento_id: str, texto: str, justificativa: str | None = None) -> Atendimento:
        t = self._texto_valido(texto)
        acao = self._acao(atendimento_id, operador, TipoAcao.RESPONDER, justificativa or "Resposta manual ao cliente")
        a = self._carregar(atendimento_id)
        self._exigir_dono(a, operador, "responder")
        if a.status in (SA.ENCERRADO, SA.EM_PROCESSAMENTO):
            raise AcaoNaoPermitida(f"Não é possível responder com o atendimento em {a.status.value}.")
        if a.status is SA.RESPONDIDO:
            novo = a.registrar_atividade()
        elif a.status is SA.ABERTO:
            novo = a.transitar(SA.EM_PROCESSAMENTO).transitar(SA.RESPONDIDO)
        else:
            novo = a.transitar(SA.RESPONDIDO)
        pend = self._at.proposta_pendente(a.id)                            # a proposta fica superada pela resposta manual
        msg = Mensagem(atendimento_id=a.id, autor=Autor.OPERADOR, texto=t)
        return self._efetivar(a, novo, acao, msg=msg, proposta=pend, estado=EstadoProposta.SUBSTITUIDA if pend else None,
                              texto=t)

    def devolver(self, operador: str, atendimento_id: str, justificativa: str) -> Atendimento:
        acao = self._acao(atendimento_id, operador, TipoAcao.DEVOLVER, justificativa)
        a = self._carregar(atendimento_id)
        self._exigir_dono(a, operador, "devolver ao sistema")
        if a.status in (SA.AGUARDANDO_OPERADOR, SA.EM_PROCESSAMENTO):
            raise AcaoNaoPermitida("Há cliente aguardando: responda ao cliente (ou encerre) antes de devolver ao sistema.")
        return self._efetivar(a, a.devolver_ao_sistema(), acao)

    def encerrar(self, operador: str, atendimento_id: str, justificativa: str) -> Atendimento:
        acao = self._acao(atendimento_id, operador, TipoAcao.ENCERRAR, justificativa)
        a = self._carregar(atendimento_id)
        if a.status is SA.ENCERRADO:
            raise AcaoNaoPermitida("Este atendimento já está encerrado.")
        novo = a.transitar(SA.ENCERRADO).model_copy(update={"modo": Modo.AUTOMATICO, "operador_id": None})
        pend = self._at.proposta_pendente(a.id)
        return self._efetivar(a, novo, acao, proposta=pend, estado=EstadoProposta.SUBSTITUIDA if pend else None)
