"""Caso de uso EnviarMensagem: o cliente escreve, o Agente de Atendimento conduz o turno.

Concorrencia: o turno e "reservado" por uma transicao otimista para EM_PROCESSAMENTO (so um vence; os demais
recebem AtendimentoOcupado). A chamada ao LLM roda FORA de qualquer transacao. Ao terminar, a gravacao do
resultado tambem e otimista: se o operador mexeu no atendimento enquanto o agente trabalhava, a resposta NAO
vai ao cliente: fica retida como proposta para o operador, com o motivo no trace.
"""
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from src.application.agente_atendimento import ContextoTurno, ResultadoTurno
from src.domain.atendimento import Atendimento, Autor, Mensagem, Modo, Proposta
from src.domain.atendimento import StatusAtendimento as SA
from src.domain.errors import AtendimentoNaoEncontrado, AtendimentoOcupado, ConflitoDeVersao
from src.ports.eventos import EventosPort
from src.ports.repositorios import AtendimentoRepository, ClienteRepository, PedidoRepository
from src.ports.trace import TraceEvent, TracePort

log = logging.getLogger(__name__)


@dataclass
class ResultadoEnvio:
    atendimento: Atendimento
    mensagens: list[Mensagem] = field(default_factory=list)   # o que foi gravado neste envio (cliente + agente)
    pausado: bool = False
    motivos: list[str] = field(default_factory=list)
    erro: str | None = None


class EnviarMensagem:
    def __init__(self, clientes: ClienteRepository, pedidos: PedidoRepository, atendimentos: AtendimentoRepository,
                 agente: Any, trace: TracePort, eventos: EventosPort | None = None):
        self._eventos = eventos
        self._clientes, self._pedidos, self._at, self._agente, self._trace = clientes, pedidos, atendimentos, agente, trace

    def _pub(self, atendimento_id: str, tipo: str, dados: dict[str, Any]) -> None:
        """Tempo real: falha ao notificar nao pode derrubar o atendimento (o estado ja esta gravado); fica em log."""
        if self._eventos is None:
            return
        try:
            self._eventos.publicar(atendimento_id, tipo, dados)
        except Exception as e:  # noqa: BLE001
            log.warning("falha ao publicar evento %s de %s: %s", tipo, atendimento_id, e)

    def _emit(self, a: Atendimento, execucao: str, agente: str, etapa: str, **kw: Any) -> None:
        self._trace.record(TraceEvent(execucao=execucao, ticket_id=a.id, agente=agente, etapa=etapa, **kw))

    def executar(self, cliente_id: str, atendimento_id: str, texto: str, atalho: str | None = None) -> ResultadoEnvio:
        a = self._at.obter_do_cliente(atendimento_id, cliente_id)
        if a is None:
            raise AtendimentoNaoEncontrado(f"atendimento {atendimento_id} não encontrado")
        msg = Mensagem(atendimento_id=a.id, autor=Autor.CLIENTE, texto=texto)        # ValueError se vazia
        if a.status is SA.EM_PROCESSAMENTO:
            raise AtendimentoOcupado("o atendimento está processando a mensagem anterior")
        execucao = uuid.uuid4().hex

        if a.status is SA.AGUARDANDO_OPERADOR or a.modo is Modo.OPERADOR:
            return self._so_guardar(a, msg, execucao, atalho)

        em_proc = a.transitar(SA.EM_PROCESSAMENTO)          # TransicaoInvalida se ENCERRADO
        try:
            self._at.salvar(em_proc, versao_esperada=a.versao)
        except ConflitoDeVersao as e:
            raise AtendimentoOcupado("o atendimento foi alterado por outra requisição; tente novamente") from e
        self._pub(a.id, "status", {"status": em_proc.status.value})
        gravada = self._at.adicionar_mensagem(msg)
        self._pub(a.id, "mensagem", {"autor": "CLIENTE", "mensagem_id": gravada.id})
        self._pub(a.id, "digitando", {"digitando": True})
        self._emit(a, execucao, "cliente", "mensagem_cliente", entrada_projetada={"texto": msg.texto, "atalho": atalho})

        cliente = self._clientes.obter(cliente_id)
        pedido = self._pedidos.obter(a.pedido_id, cliente_id) if a.pedido_id else None
        ctx = ContextoTurno(atendimento=em_proc, cliente=cliente, mensagens=self._at.mensagens(a.id), pedido=pedido,
                            execucao=execucao, atalho=atalho)
        erro: str | None = None
        try:
            res = self._agente.turno(ctx)
        except Exception as e:  # noqa: BLE001 - nunca engolir: vira pausa explicita com o erro registrado
            erro = str(e) if type(e).__name__ == "AgenteFalhou" else f"erro inesperado ({type(e).__name__}): {e}"
            res = ResultadoTurno(proposta={"erro": erro, "motivos": ["falha_no_atendimento"]},
                                 motivos_pausa=["falha_no_atendimento"])
        return self._concluir(em_proc, gravada, res, execucao, erro)

    # ---------- caminhos ----------
    def _so_guardar(self, a: Atendimento, msg: Mensagem, execucao: str, atalho: str | None) -> ResultadoEnvio:
        """Atendimento ja esta com o operador (pausado ou assumido): a mensagem e guardada e nada e respondido."""
        atual = a
        if a.status is not SA.AGUARDANDO_OPERADOR:
            try:
                p = a.transitar(SA.EM_PROCESSAMENTO)
                self._at.salvar(p, a.versao)
                atual = p.transitar(SA.AGUARDANDO_OPERADOR)
                self._at.salvar(atual, p.versao)
            except ConflitoDeVersao as e:
                raise AtendimentoOcupado("o atendimento foi alterado por outra requisição; tente novamente") from e
        gravada = self._at.adicionar_mensagem(msg)
        self._pub(a.id, "mensagem", {"autor": "CLIENTE", "mensagem_id": gravada.id})
        if atual.status is not a.status:
            self._pub(a.id, "status", {"status": atual.status.value})
        self._emit(a, execucao, "cliente", "mensagem_cliente", entrada_projetada={"texto": msg.texto, "atalho": atalho},
                   decisao={"retida_para_operador": True})
        return ResultadoEnvio(atendimento=atual, mensagens=[gravada], pausado=True, motivos=["aguardando_operador"])

    def _concluir(self, em_proc: Atendimento, gravada: Mensagem, res: ResultadoTurno, execucao: str,
                  erro: str | None) -> ResultadoEnvio:
        alvo = SA.AGUARDANDO_OPERADOR if res.motivos_pausa else SA.RESPONDIDO
        cur = self._at.obter(em_proc.id)
        if cur is not None and cur.versao == em_proc.versao:
            try:
                final = em_proc.transitar(alvo)
                self._at.salvar(final, versao_esperada=em_proc.versao)
            except ConflitoDeVersao:
                cur = None
            else:
                return self._entregar(final, gravada, res, execucao, erro)
        return self._reter(em_proc, gravada, res, execucao, erro)

    def _entregar(self, final: Atendimento, gravada: Mensagem, res: ResultadoTurno, execucao: str,
                  erro: str | None) -> ResultadoEnvio:
        gravadas = [gravada]
        if res.mensagem is not None:
            gravadas.append(self._at.adicionar_mensagem(res.mensagem))
            self._pub(final.id, "mensagem", {"autor": "ATENDIMENTO", "mensagem_id": gravadas[-1].id})
        if res.proposta is not None:
            self._at.salvar_proposta(Proposta(atendimento_id=final.id, execucao=execucao, conteudo=res.proposta))
            self._pub(final.id, "proposta", {"motivos": list(res.proposta.get("motivos", res.motivos_pausa)),
                                             "erro": res.proposta.get("erro")})
        self._pub(final.id, "status", {"status": final.status.value})
        self._pub(final.id, "digitando", {"digitando": False})
        self._emit(final, execucao, "orquestrador", "turno_concluido", status=final.status.value,
                   erros=[erro] if erro else [], decisao={"motivos_pausa": res.motivos_pausa,
                                                          "resposta_entregue": res.mensagem is not None})
        return ResultadoEnvio(atendimento=final, mensagens=gravadas, pausado=bool(res.motivos_pausa),
                               motivos=list(res.motivos_pausa), erro=erro)

    def _reter(self, em_proc: Atendimento, gravada: Mensagem, res: ResultadoTurno, execucao: str,
               erro: str | None) -> ResultadoEnvio:
        """O atendimento mudou (ex.: operador assumiu) durante o turno: a resposta do agente nao e entregue."""
        motivos = [*res.motivos_pausa, "concorrencia"]
        conteudo: dict[str, Any] = {**(res.proposta or {}), "motivos": motivos}
        if res.mensagem is not None:
            conteudo["resposta_do_agente"] = {"texto": res.mensagem.texto, "meta": res.mensagem.meta}
        self._at.salvar_proposta(Proposta(atendimento_id=em_proc.id, execucao=execucao, conteudo=conteudo))
        atual = self._garantir_pausa(em_proc.id)
        self._pub(em_proc.id, "proposta", {"motivos": motivos, "erro": erro})
        self._pub(em_proc.id, "status", {"status": atual.status.value})
        self._pub(em_proc.id, "digitando", {"digitando": False})
        self._emit(em_proc, execucao, "orquestrador", "resultado_retido_por_concorrencia",
                   status=atual.status.value, erros=[erro] if erro else [],
                   decisao={"motivo": "o atendimento foi alterado durante o processamento (ex.: operador assumiu)"})
        self._emit(em_proc, execucao, "orquestrador", "turno_concluido", status=atual.status.value,
                   decisao={"motivos_pausa": motivos, "resposta_entregue": False}, erros=[erro] if erro else [])
        return ResultadoEnvio(atendimento=atual, mensagens=[gravada], pausado=True, motivos=motivos, erro=erro)

    def _garantir_pausa(self, atendimento_id: str) -> Atendimento:
        """Se o atendimento ficou preso em EM_PROCESSAMENTO, leva-o a AGUARDANDO_OPERADOR (tentativas otimistas)."""
        for _ in range(5):
            cur = self._at.obter(atendimento_id)
            if cur.status is not SA.EM_PROCESSAMENTO:
                return cur
            try:
                novo = cur.transitar(SA.AGUARDANDO_OPERADOR)
                self._at.salvar(novo, versao_esperada=cur.versao)
                return novo
            except ConflitoDeVersao:
                continue
        return self._at.obter(atendimento_id)
