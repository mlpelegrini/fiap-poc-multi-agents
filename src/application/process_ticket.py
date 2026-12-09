"""Caso de uso: classificador -> subagentes (RAG) -> compositor, com estado isolado por chamado.

Falhas nunca sao escondidas: sao registradas no estado (`erros`) e no trace, levam o status a ERRO e
sao explicadas ao usuario (pelo compositor; se ele tambem falhar, por uma mensagem estatica honesta).
Cada passo grava um evento no trace logo que termina, para que uma falha posterior nao apague o rastro.
"""
import uuid
from typing import Any

from pydantic import BaseModel, Field

from src.application.area_agent import AgentResult, AreaAgent, consulta_do_ticket
from src.application.classifier import ClassificationResult, Classifier
from src.application.composer import Composer, ComposerResult
from src.domain.area import Area
from src.domain.hitl import SinaisFluxo
from src.domain.errors import ClassificationError, ComposerError, LLMError, RetrievalError
from src.domain.gaps import conflitos_do_roteamento
from src.domain.models import Gap, GapType, Ticket
from src.domain.resposta import Desfecho, RespostaUsuario
from src.domain.state import TicketState, project_for_agent, project_for_classifier, project_for_composer
from src.domain.status import TicketStatus
from src.ports.llm import ToolCall
from src.ports.ticket_handler import TicketResult
from src.ports.retriever import RetrieverPort
from src.ports.trace import ChunkTrace, TraceEvent, TracePort


class TicketOutcome(BaseModel):
    execucao: str
    state: TicketState
    resposta: RespostaUsuario
    classificacao: ClassificationResult | None = None
    agentes: dict[Area, AgentResult] = Field(default_factory=dict)
    composicao: ComposerResult | None = None


def resposta_de_falha() -> RespostaUsuario:
    """Unica mensagem estatica do sistema: so quando nem o compositor consegue responder.

    Nao afirma solucao nem inventa conteudo sobre o chamado: apenas informa a falha e o proximo passo.
    """
    return RespostaUsuario(
        status=TicketStatus.ERRO, desfecho=Desfecho.IMPOSSIBILIDADE,
        mensagem=("Não conseguimos concluir a análise do seu chamado agora por uma falha no nosso "
                  "atendimento automático. Isso não significa que seu pedido foi negado."),
        proximos_passos=["Tente novamente em alguns minutos.",
                         "Se o problema continuar, procure o atendimento humano informando o número do chamado."],
        avisos=["Ocorreu uma falha interna e a análise do chamado não foi concluída."])


def _gaps(gaps: list[Gap]) -> list[dict[str, str]]:
    return [{"tipo": g.tipo.value, "descricao": g.descricao} for g in gaps]


class ProcessTicket:
    def __init__(self, classifier: Classifier, agents: dict[Area, AreaAgent], composer: Composer,
                 trace: TracePort, retriever: RetrieverPort, k: int = 5):
        self._classifier, self._agents, self._composer, self._trace = classifier, agents, composer, trace
        self._retriever, self._k = retriever, k  # so para verificar a rota contra a base (sem filtro de area)

    # ---- trace ----
    def _emit(self, state: TicketState, execucao: str, agente: str, etapa: str, **campos: Any) -> None:
        self._trace.record(TraceEvent(execucao=execucao, ticket_id=state.ticket.id, agente=agente,
                                      etapa=etapa, **campos))

    def handle(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> TicketResult:
        """Implementa TicketHandlerPort: so o necessario para as interfaces; o detalhe esta no trace."""
        out = self.run(ticket, excluir_ids)
        rota = out.state.routing
        gaps = [g.tipo.value for p in out.state.pareceres for g in p.gaps] + [g.tipo.value for g in out.state.gaps_roteamento()]
        confs = [e.confianca for e in rota.escolhas] if rota else []
        sinais = SinaisFluxo(status=out.state.status, confianca_minima=min(confs) if confs else None,
                             n_areas=len(rota.areas) if rota else 0, tipos_de_lacuna=sorted(set(gaps)))
        return TicketResult(ticket_id=ticket.id, execucao=out.execucao, status=out.state.status,
                            areas=[a.value for a in rota.areas] if rota else [], resposta=out.resposta, sinais=sinais)

    def run(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> TicketOutcome:
        execucao = uuid.uuid4().hex
        state = TicketState(ticket=ticket)  # um estado novo por chamado: nada e compartilhado
        emit = lambda agente, etapa, **kw: self._emit(state, execucao, agente, etapa, **kw)  # noqa: E731
        emit("orquestrador", "ticket_recebido", entrada_projetada=ticket.model_dump(),
             decisao={"excluir_ids": sorted(excluir_ids)}, status=state.status.value)

        try:
            classificacao = self._classifier.classify(ticket)
        except (ClassificationError, LLMError) as e:
            state.fail(f"classificacao falhou: {e}")
            emit("classificador", "classificacao", entrada_projetada=project_for_classifier(ticket),
                 tool_calls=list(getattr(e, "tool_calls", [])), erros=[str(e)], status=state.status.value)
            return self._encerrar_com_erro(state, execucao, emit, [Gap(tipo=GapType.ERRO, descricao=str(e))])
        d = classificacao.decision
        state.set_routing(d)
        emit("classificador", "classificacao", entrada_projetada=project_for_classifier(ticket),
             tool_calls=classificacao.tool_calls, status=state.status.value,
             decisao={"areas": [a.value for a in d.areas], "sem_rota": d.sem_rota, "multiarea": d.multiarea,
                      "mensagem_modelo": d.mensagem_modelo, "baixa_confianca": d.baixa_confianca(),
                      "precisa_escalar": d.precisa_escalar,
                      "escolhas": [e.model_dump(mode="json") for e in d.escolhas],
                      "tentativas_invalidas": classificacao.tentativas_invalidas})

        if d.areas:
            try:
                self._verificar_rota(state, emit, excluir_ids)
            except RetrievalError as e:
                state.fail(f"verificacao da rota contra a base falhou: {e}")
                emit("orquestrador", "verificacao_base", erros=[str(e)], status=state.status.value,
                     decisao={"areas": [a.value for a in d.areas]})
                return self._encerrar_com_erro(state, execucao, emit, [Gap(tipo=GapType.ERRO, descricao=str(e))])

        resultados: dict[Area, AgentResult] = {}
        for area in d.areas:
            r = resultados[area] = self._agents[area].run(ticket, excluir_ids)
            state.add_parecer(r.parecer)
            p, citados = r.parecer, {e.chunk_id for e in r.parecer.evidencias}
            emit(f"subagente:{area.value}", "subagente", entrada_projetada=project_for_agent(ticket, area),
                 tool_calls=r.tool_calls, gaps=_gaps(p.gaps), status=p.status_sugerido.value,
                 chunks=[ChunkTrace(id=e.chunk_id, score=e.score, texto=e.texto, linha_csv=e.linha_csv,
                                    classe=e.classe, usado=e.chunk_id in citados) for e in r.recuperados],
                 decisao={"status_sugerido": p.status_sugerido.value, "conclusao": p.conclusao,
                          "acoes_cliente": p.acoes_cliente, "fontes_citadas": sorted(citados),
                          "regras_aplicadas": [{"id": ra.regra.id, "como_se_aplica": ra.como_se_aplica}
                                               for ra in p.regras_aplicadas],
                          # politica oficial: versao (data de referencia) e trechos que o subagente recebeu
                          "politica_vigente_em": r.data_referencia,
                          "trechos_politica": [t.id for t in r.trechos_politica],
                          "tentativas_invalidas": r.tentativas_invalidas},
                 erros=[g.descricao for g in p.gaps if g.tipo is GapType.ERRO])

        proposto = state.proposed_status()
        entrada_comp = project_for_composer(ticket, state.pareceres, proposto)
        try:
            composicao = self._composer.compor(ticket, state.pareceres, proposto, state.gaps_roteamento(),
                                               d.mensagem_modelo)
        except ComposerError as e:
            state.fail(f"composicao falhou: {e}")
            emit("compositor", "composicao", entrada_projetada=entrada_comp, erros=[str(e)],
                 tool_calls=list(e.tool_calls), status=state.status.value)
            resposta = resposta_de_falha()
            self._emit_final(emit, state, resposta)
            return TicketOutcome(execucao=execucao, state=state, resposta=resposta, classificacao=classificacao,
                                 agentes=resultados)
        state.finalize(composicao.resposta.status)
        emit("compositor", "composicao", entrada_projetada=entrada_comp, tool_calls=composicao.tool_calls,
             status=composicao.resposta.status.value,
             decisao={"status_proposto": proposto.value if proposto else None,
                      "desfecho": composicao.resposta.desfecho.value,
                      "tentativas_invalidas": composicao.tentativas_invalidas})
        self._emit_final(emit, state, composicao.resposta)
        return TicketOutcome(execucao=execucao, state=state, resposta=composicao.resposta, classificacao=classificacao,
                             agentes=resultados, composicao=composicao)

    def _verificar_rota(self, state: TicketState, emit, excluir_ids: frozenset[str]) -> None:
        """Compara a rota com a categoria do cliente e com os casos mais parecidos de TODA a base (uma vez)."""
        ticket, areas = state.ticket, state.routing.areas
        evs = self._retriever.search(consulta_do_ticket(ticket), k=self._k, excluir_ids=excluir_ids)
        gaps = conflitos_do_roteamento(ticket, areas, evs)
        state.set_alertas_roteamento(gaps)
        emit("orquestrador", "verificacao_base", gaps=_gaps(gaps), status=state.status.value,
             chunks=[ChunkTrace(id=e.chunk_id, score=e.score, texto=e.texto, linha_csv=e.linha_csv,
                                classe=e.classe, usado=False) for e in evs],
             decisao={"areas": [a.value for a in areas], "categoria_informada": ticket.categoria_informada,
                      "classes_recuperadas": [e.classe for e in evs]})

    def _emit_final(self, emit, state: TicketState, resposta: RespostaUsuario) -> None:
        emit("orquestrador", "status_final", status=state.status.value, erros=list(state.erros),
             decisao={"desfecho": resposta.desfecho.value, "mensagem_ao_usuario": resposta.mensagem,
                      "proximos_passos": resposta.proximos_passos, "avisos": resposta.avisos,
                      "fontes": resposta.fontes})

    def _encerrar_com_erro(self, state: TicketState, execucao: str, emit, gaps: list[Gap]) -> TicketOutcome:
        entrada = project_for_composer(state.ticket, state.pareceres, TicketStatus.ERRO)
        try:
            comp = self._composer.compor(state.ticket, state.pareceres, TicketStatus.ERRO, gaps, None)
        except ComposerError as e:
            state.erros.append(f"composicao falhou: {e}")
            emit("compositor", "composicao", entrada_projetada=entrada, erros=[str(e)], status="ERRO")
            resposta = resposta_de_falha()
            self._emit_final(emit, state, resposta)
            return TicketOutcome(execucao=execucao, state=state, resposta=resposta)
        emit("compositor", "composicao", entrada_projetada=entrada, tool_calls=comp.tool_calls, status="ERRO",
             decisao={"status_proposto": "ERRO", "desfecho": comp.resposta.desfecho.value,
                      "tentativas_invalidas": comp.tentativas_invalidas})
        self._emit_final(emit, state, comp.resposta)
        return TicketOutcome(execucao=execucao, state=state, resposta=comp.resposta, composicao=comp)
