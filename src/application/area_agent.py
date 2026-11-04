"""Subagente de area: consulta o RAG e emite um parecer estruturado e fundamentado nas fontes."""
import json
from typing import Any

from pydantic import BaseModel, Field

from src.application.area_prompts import AREA_PROMPTS
from src.application.prompting import delimit_as_data
from src.domain.area import Area
from src.domain.coherence import GAP_BASE_SEM_POLITICA, incoerencias_do_parecer
from src.domain.errors import LLMError, RetrievalError
from src.domain.gaps import detect_conflicts, detect_retrieval_gaps
from src.domain.models import Evidence, Gap, GapType, Ticket
from src.domain.parecer import Parecer
from src.domain.policy import LIMIARES, Limiares
from src.application.contexto import com_contexto
from src.domain.state import project_for_agent
from src.domain.status import TicketStatus
from src.ports.llm import LLMPort, LLMResponse, ToolCall, ToolSpec
from src.ports.retriever import RetrieverPort

_FINAIS = [s.value for s in TicketStatus if s.is_final]

PARECER_TOOL = ToolSpec(
    name="emitir_parecer",
    description="Registra o parecer final da area sobre o chamado. Chame exatamente uma vez.",
    parameters={
        "type": "object",
        "properties": {
            "status_sugerido": {"type": "string", "enum": _FINAIS,
                                "description": "Obrigatorio. Desfecho que o parecer sustenta."},
            "conclusao": {"type": "string", "description": "Parecer em linguagem simples sobre o caso atual."},
            "acoes_cliente": {"type": "array", "items": {"type": "string"},
                              "description": "O que o cliente precisa enviar ou fazer, se aplicavel."},
            "fontes_citadas": {"type": "array", "items": {"type": "string"},
                               "description": "Ids de <casos_anteriores> que embasaram o parecer."},
            "dados_faltantes": {"type": "array", "items": {"type": "string"},
                                "description": "Informacoes que o chamado nao trouxe e sao necessarias."},
            "dados_conflitantes": {"type": "array", "items": {"type": "string"},
                                   "description": "Contradicoes entre o relato do cliente e os dados do sistema "
                                                  "(ex.: pedido_status). Descreva cada uma; nao as resolva sozinho."},
        },
        "required": ["conclusao", "status_sugerido", "fontes_citadas"],
    },
)


class AgentResult(BaseModel):
    parecer: Parecer
    recuperados: list[Evidence] = Field(default_factory=list)  # tudo que o RAG trouxe (para o trace)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class SaidaInvalida(ValueError):
    """Resposta do modelo fora do contrato de emitir_parecer."""


def _ler_saida(resp: LLMResponse, ids_recuperados: set[str]) -> dict[str, Any]:
    if len(resp.tool_calls) != 1 or resp.tool_calls[0].name != PARECER_TOOL.name:
        raise SaidaInvalida(
            f"o modelo deveria chamar exatamente uma vez a tool emitir_parecer "
            f"(chamou: {[c.name for c in resp.tool_calls] or 'nenhuma'})")
    a = resp.tool_calls[0].arguments
    if not isinstance(a.get("conclusao"), str) or not a["conclusao"].strip():
        raise SaidaInvalida("campo conclusao ausente ou vazio")
    if a.get("status_sugerido") not in _FINAIS:
        raise SaidaInvalida(f"status_sugerido invalido: {a.get('status_sugerido')!r}")
    for campo in ("fontes_citadas", "acoes_cliente", "dados_faltantes", "dados_conflitantes"):
        v = a.get(campo, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise SaidaInvalida(f"campo {campo} deve ser lista de textos")
    desconhecidas = set(a["fontes_citadas"]) - ids_recuperados
    if desconhecidas:
        raise SaidaInvalida(f"fontes citadas que nao foram recuperadas: {sorted(desconhecidas)}")
    return a


class AreaAgent:
    def __init__(self, area: Area, llm: LLMPort, retriever: RetrieverPort, k: int = 5,
                 limiares: Limiares = LIMIARES):
        self.area = area
        self._llm, self._retriever, self._k, self._limiares = llm, retriever, k, limiares

    def _falha(self, motivo: str, gaps: list[Gap], recuperados: list[Evidence],
               resp: LLMResponse | None = None) -> AgentResult:
        parecer = Parecer(
            area=self.area, status_sugerido=TicketStatus.ERRO,
            conclusao=f"Nao foi possivel concluir a analise da area {self.area.value}: {motivo}",
            gaps=[*gaps, Gap(tipo=GapType.ERRO, descricao=motivo)])
        return AgentResult(parecer=parecer, recuperados=recuperados,
                           tool_calls=resp.tool_calls if resp else [], raw=resp.raw if resp else {})

    def run(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> AgentResult:
        projecao = project_for_agent(ticket, self.area)
        consulta = f"{ticket.produto or ''}. {ticket.texto}".strip(". ")
        try:
            recuperados = self._retriever.search(consulta, k=self._k, excluir_ids=excluir_ids)
        except RetrievalError as e:
            return self._falha(f"falha na recuperacao de casos: {e}", [], [])
        gaps = (detect_retrieval_gaps(recuperados, self._limiares.recuperacao_minima)
                + detect_conflicts(ticket, self.area, recuperados))
        user = "\n\n".join([
            delimit_as_data("ticket_data", json.dumps(projecao, ensure_ascii=False)),
            delimit_as_data("casos_anteriores", json.dumps(
                [{"id": e.chunk_id, "fonte": e.fonte, "classe_na_base": e.classe,
                  "similaridade": round(e.score, 3), "texto": e.texto} for e in recuperados],
                ensure_ascii=False)),
            delimit_as_data("lacunas_detectadas", json.dumps(
                [{"tipo": g.tipo.value, "descricao": g.descricao} for g in gaps], ensure_ascii=False)),
        ])
        try:
            resp = self._llm.chat(com_contexto(AREA_PROMPTS[self.area], ticket), user, [PARECER_TOOL], tool_choice=PARECER_TOOL.name)
        except LLMError as e:
            return self._falha(f"falha ao consultar o modelo: {e}", gaps, recuperados)
        try:
            a = _ler_saida(resp, {e.chunk_id for e in recuperados})
        except SaidaInvalida as e:
            return self._falha(f"saida invalida do modelo: {e}", gaps, recuperados, resp)

        citadas = set(a["fontes_citadas"])
        faltantes = [d for d in a.get("dados_faltantes", []) if d.strip()]
        if faltantes:
            gaps = [*gaps, Gap(tipo=GapType.AUSENTE,
                               descricao="O chamado nao informa: " + "; ".join(faltantes) + ".")]
        conflitos = [d.strip() for d in a.get("dados_conflitantes", []) if d.strip()]
        gaps = [*gaps, *(Gap(tipo=GapType.CONFLITANTE, descricao=f"O relato diverge dos dados do pedido: {c}")
                         for c in conflitos)]
        gaps = [*gaps, GAP_BASE_SEM_POLITICA]
        status = TicketStatus(a["status_sugerido"])
        acoes = a.get("acoes_cliente", [])
        evidencias = [e for e in recuperados if e.chunk_id in citadas]
        problemas = incoerencias_do_parecer(status, gaps, acoes)
        if problemas:  # nunca contornar em silencio: vira ERRO com a causa registrada
            gaps = [*gaps, Gap(tipo=GapType.ERRO, descricao="Parecer incoerente do modelo: " + "; ".join(problemas))]
            status, acoes = TicketStatus.ERRO, []
        parecer = Parecer(area=self.area, conclusao=a["conclusao"], status_sugerido=status,
                          evidencias=evidencias, gaps=gaps, acoes_cliente=acoes)
        return AgentResult(parecer=parecer, recuperados=recuperados, tool_calls=resp.tool_calls, raw=resp.raw)


def build_area_agents(llm: LLMPort, retriever: RetrieverPort, k: int = 5,
                      limiares: Limiares = LIMIARES) -> dict[Area, AreaAgent]:
    """Cinco subagentes independentes (prompt proprio por area), compartilhando apenas as portas."""
    return {a: AreaAgent(a, llm, retriever, k=k, limiares=limiares) for a in Area}
