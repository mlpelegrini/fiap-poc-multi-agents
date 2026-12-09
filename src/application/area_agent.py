"""Subagente de area: consulta o RAG e emite um parecer estruturado e fundamentado nas fontes."""
import json
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from src.application.area_prompts import AREA_PROMPTS, AREA_PROMPTS_COM_POLITICA
from src.application.contexto import com_contexto
from src.application.prompting import delimit_as_data, feedback_de_validacao
from src.domain.area import CLASSES_DA_BASE, Area
from src.domain.coherence import GAP_SEM_REGRA_APLICADA, incoerencias_do_parecer
from src.domain.errors import LLMError, RetrievalError
from src.domain.fundamentacao import prazos_nao_fundamentados
from src.domain.gaps import detect_retrieval_gaps
from src.domain.models import Evidence, Gap, GapType, Ticket
from src.domain.parecer import Parecer
from src.domain.policy import LIMIARES, Limiares
from src.domain.politica import RegraAplicada, RegraPolitica
from src.domain.state import project_for_agent
from src.domain.status import TicketStatus
from src.ports.llm import LLMPort, LLMResponse, ToolCall, ToolSpec
from src.ports.politicas import PoliticaPort
from src.ports.retriever import RetrieverPort

MAX_REPETICOES = 1  # uma nova tentativa com feedback da validacao; a segunda falha vira ERRO explicito
K_POLITICA = 6      # trechos de politica por subagente (medido com as 62 perguntas de KM&PE)
_FINAIS = [s.value for s in TicketStatus if s.is_final]

_PROPRIEDADES = {
    "status_sugerido": {"type": "string", "enum": _FINAIS,
                        "description": "Obrigatorio. Desfecho que o parecer sustenta."},
    "conclusao": {"type": "string", "description": "Parecer em linguagem simples sobre o caso atual."},
    "acoes_cliente": {"type": "array", "items": {"type": "string"},
                      "description": "O que o cliente precisa enviar ou fazer, se aplicavel."},
    "fontes_citadas": {"type": "array", "items": {"type": "string"},
                       "description": "Ids de <casos_anteriores> que embasaram o parecer."},
    "dados_faltantes": {"type": "array", "items": {"type": "string"},
                        "description": "Informacoes que o chamado nao trouxe e sao necessarias."},
}
_DADOS_CONFLITANTES = {
    "type": "array", "items": {"type": "string"},
    "description": ("Somente contradicoes entre o relato do cliente e um dado do sistema presente em <ticket_data> "
                    "(pedido_status, data_compra). A propria reclamacao (ex.: recebeu cor diferente da pedida) nao e "
                    "conflito; informacao que falta vai em dados_faltantes. Descreva cada uma; nao as resolva sozinho."),
}


_REGRAS_APLICADAS = {
    "type": "array",
    "items": {"type": "object",
              "properties": {"id": {"type": "string", "description": "Id do trecho em <politica_da_area>."},
                             "como_se_aplica": {"type": "string",
                                                "description": "Fato deste caso que aciona a regra e o efeito dela."}},
              "required": ["id", "como_se_aplica"]},
    "description": ("So as regras de <politica_da_area> que determinam o status ou o que se pede ao cliente. "
                    "Vazio se nenhuma cobre o caso."),
}


def parecer_tool(com_dados_do_sistema: bool, com_politica: bool = False,
                 ids_regras: list[str] | None = None) -> ToolSpec:
    """`dados_conflitantes` so existe quando o chamado traz dados do sistema: sem eles nao ha com o que o relato
    possa conflitar (medido: o modelo usava o campo para a propria reclamacao ou para dado ausente).
    `regras_aplicadas` so existe quando a area tem politica. Com `ids_regras`, o id citado fica restrito (enum) aos
    trechos recebidos: medido no gate, o modelo citava regras reais da central que nao estavam entre eles."""
    props = dict(_PROPRIEDADES)
    if com_politica or ids_regras:
        props["regras_aplicadas"] = _REGRAS_APLICADAS
        if ids_regras:
            item = _REGRAS_APLICADAS["items"]
            props["regras_aplicadas"] = {**_REGRAS_APLICADAS, "items": {**item, "properties": {
                **item["properties"], "id": {**item["properties"]["id"], "enum": list(ids_regras)}}}}
    if com_dados_do_sistema:
        props["dados_conflitantes"] = _DADOS_CONFLITANTES
    return ToolSpec(name="emitir_parecer",
                    description="Registra o parecer final da area sobre o chamado. Chame exatamente uma vez.",
                    parameters={"type": "object", "properties": props,
                                "required": ["conclusao", "status_sugerido", "fontes_citadas"]})


PARECER_TOOL = parecer_tool(com_dados_do_sistema=True)


def tem_dados_do_sistema(ticket: Ticket) -> bool:
    return ticket.pedido_status is not None or ticket.data_compra is not None


def data_referencia(ticket: Ticket) -> str:
    """Data que decide a politica vigente: a abertura do chamado (hoje, se o chamado nao trouxer)."""
    return ticket.data_abertura or date.today().isoformat()


def consulta_do_ticket(ticket: Ticket) -> str:
    """Texto usado para consultar a base (o mesmo para subagentes e verificacao do roteamento): so o relato,
    como o conteudo indexado (ver Chamado.conteudo_indexado). O produto segue para o modelo na projecao."""
    return ticket.texto


class AgentResult(BaseModel):
    parecer: Parecer
    recuperados: list[Evidence] = Field(default_factory=list)  # tudo que o RAG trouxe (para o trace)
    trechos_politica: list[RegraPolitica] = Field(default_factory=list)  # politica recuperada (para o trace)
    data_referencia: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)
    tentativas_invalidas: list[str] = Field(default_factory=list)  # motivos das tentativas recusadas (auditoria)


class SaidaInvalida(ValueError):
    """Resposta do modelo fora do contrato de emitir_parecer."""


def _ler_saida(resp: LLMResponse, ids_recuperados: set[str], aceita_conflitos: bool = True,
               ids_regras: set[str] = frozenset()) -> dict[str, Any]:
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
    if not aceita_conflitos and any(x.strip() for x in a.get("dados_conflitantes", [])):
        raise SaidaInvalida("dados_conflitantes so pode ser usado quando o chamado traz dados do sistema "
                            "(pedido_status, data_compra); use dados_faltantes para o que falta")
    desconhecidas = set(a["fontes_citadas"]) - ids_recuperados
    if desconhecidas:
        raise SaidaInvalida(f"fontes citadas que nao foram recuperadas: {sorted(desconhecidas)}")
    _validar_regras(a.get("regras_aplicadas", []), ids_regras)
    return a


def _validar_regras(citadas: Any, ids_regras: set[str]) -> None:
    if not isinstance(citadas, list) or not all(isinstance(c, dict) for c in citadas):
        raise SaidaInvalida("campo regras_aplicadas deve ser lista de objetos {id, como_se_aplica}")
    ids = [c.get("id") for c in citadas]
    if sem := [i for i, c in zip(ids, citadas) if not isinstance(c.get("como_se_aplica"), str)
               or not c["como_se_aplica"].strip()]:
        raise SaidaInvalida(f"regra citada sem como_se_aplica (diga o fato do caso que a aciona): {sem}")
    if inexistentes := sorted({i for i in ids if i not in ids_regras}, key=str):
        raise SaidaInvalida(f"regras citadas que nao estao na politica da area: {inexistentes} "
                            f"(cite so trechos de <politica_da_area>; ids validos: {sorted(ids_regras)})")
    if repetidas := sorted({i for i in ids if ids.count(i) > 1}, key=str):
        # caso real (AV-04): uma secao longa traz varias regras e o modelo a citava uma vez por regra
        raise SaidaInvalida(f"regra citada repetida em regras_aplicadas ({', '.join(map(str, repetidas))}): cite "
                            "cada trecho uma unica vez e junte em um so como_se_aplica todos os efeitos dele no caso")


class AreaAgent:
    def __init__(self, area: Area, llm: LLMPort, retriever: RetrieverPort, k: int = 5,
                 limiares: Limiares = LIMIARES, politicas: PoliticaPort | None = None, k_politica: int = K_POLITICA):
        self.area = area
        self._llm, self._retriever, self._k, self._limiares = llm, retriever, k, limiares
        # Sem estado por chamado no objeto: a mesma instancia atende chamados simultaneos (web e avaliacao em
        # paralelo). Caso real (gate, AV-03): trechos guardados no objeto validavam um chamado com a politica de outro.
        self._politicas, self._k_politica = politicas, k_politica

    def _falha(self, motivo: str, gaps: list[Gap], recuperados: list[Evidence],
               resp: LLMResponse | None = None, calls: list[ToolCall] | None = None,
               recusadas: list[str] | None = None, trechos: list[RegraPolitica] | None = None,
               data: str | None = None) -> AgentResult:
        parecer = Parecer(
            area=self.area, status_sugerido=TicketStatus.ERRO,
            conclusao=f"Nao foi possivel concluir a analise da area {self.area.value}: {motivo}",
            gaps=[*gaps, Gap(tipo=GapType.ERRO, descricao=motivo)])
        return AgentResult(parecer=parecer, recuperados=recuperados, tentativas_invalidas=recusadas or [],
                           trechos_politica=trechos or [], data_referencia=data,
                           tool_calls=calls if calls is not None else (resp.tool_calls if resp else []),
                           raw=resp.raw if resp else {})

    def run(self, ticket: Ticket, excluir_ids: frozenset[str] = frozenset()) -> AgentResult:
        projecao = project_for_agent(ticket, self.area)
        data = data_referencia(ticket)
        trechos: list[RegraPolitica] = []
        vigentes: list[RegraPolitica] = []
        try:  # RAG da area: so os casos registrados no assunto deste subagente
            recuperados = self._retriever.search(consulta_do_ticket(ticket), k=self._k,
                                                 classes=CLASSES_DA_BASE[self.area], excluir_ids=excluir_ids)
        except RetrievalError as e:
            return self._falha(f"falha na recuperacao de casos: {e}", [], [], data=data)
        if self._politicas is not None:
            try:  # RAG das politicas: trechos dos documentos da area vigentes na data de abertura do chamado
                trechos = self._politicas.buscar(consulta_do_ticket(ticket), self.area, data, self._k_politica)
                vigentes = self._politicas.vigentes(self.area, data)
            except RetrievalError as e:
                return self._falha(f"falha na recuperacao das politicas: {e}", [], recuperados, data=data)
        gaps = detect_retrieval_gaps(recuperados, self._limiares.recuperacao_minima)
        com_sistema = tem_dados_do_sistema(ticket)
        tool = parecer_tool(com_sistema, ids_regras=list(dict.fromkeys(r.id for r in trechos)))
        prompt = (AREA_PROMPTS_COM_POLITICA if trechos else AREA_PROMPTS)[self.area]
        blocos_politica = [delimit_as_data("politica_da_area", json.dumps(
            {"vigente_em": data,
             "trechos": [{"id": r.id, "documento": r.documento, "secao": r.titulo, "texto": r.texto}
                         for r in trechos]}, ensure_ascii=False))
        ] if trechos else []
        user = "\n\n".join([*blocos_politica,
            delimit_as_data("ticket_data", json.dumps(projecao, ensure_ascii=False)),
            delimit_as_data("casos_anteriores", json.dumps(
                [{"id": e.chunk_id, "fonte": e.fonte, "classe_na_base": e.classe,
                  "similaridade": round(e.score, 3), "texto": e.texto} for e in recuperados],
                ensure_ascii=False)),
            delimit_as_data("lacunas_detectadas", json.dumps(
                [{"tipo": g.tipo.value, "descricao": g.descricao} for g in gaps], ensure_ascii=False)),
        ])
        recusadas: list[str] = []
        calls: list[ToolCall] = []
        for tentativa in range(1 + MAX_REPETICOES):
            pedido = user + (feedback_de_validacao(recusadas[-1], PARECER_TOOL.name) if recusadas else "")
            try:
                resp = self._llm.chat(com_contexto(prompt, ticket), pedido, [tool],
                                      tool_choice=tool.name)
            except LLMError as e:  # falha de infraestrutura: nao se repete, e vira erro explicito
                return self._falha(f"falha ao consultar o modelo: {e}", gaps, recuperados, calls=calls,
                                   recusadas=recusadas, trechos=trechos, data=data)
            calls += resp.tool_calls
            ultima = tentativa == MAX_REPETICOES
            try:
                a = _ler_saida(resp, {e.chunk_id for e in recuperados}, aceita_conflitos=com_sistema,
                               ids_regras={r.id for r in trechos})
            except SaidaInvalida as e:
                if ultima:
                    return self._falha(f"saida invalida do modelo: {e}", gaps, recuperados, resp, calls, recusadas,
                                       trechos=trechos, data=data)
                recusadas.append(f"saida invalida do modelo: {e}")
                continue
            parecer = self._montar(a, gaps, recuperados, ticket, trechos, vigentes)
            problemas = [g.descricao for g in parecer.gaps if g.tipo is GapType.ERRO]
            if not problemas or ultima:
                return AgentResult(parecer=parecer, recuperados=recuperados, tool_calls=calls, raw=resp.raw,
                                   tentativas_invalidas=recusadas, trechos_politica=trechos,
                                   data_referencia=data)
            recusadas.append("; ".join(problemas))
        raise AssertionError("inalcancavel")  # o laco sempre retorna na ultima tentativa

    def _montar(self, a: dict[str, Any], gaps: list[Gap], recuperados: list[Evidence], ticket: Ticket,
                trechos: list[RegraPolitica], vigentes: list[RegraPolitica]) -> Parecer:
        citadas = set(a["fontes_citadas"])
        faltantes = [d for d in a.get("dados_faltantes", []) if d.strip()]
        if faltantes:
            gaps = [*gaps, Gap(tipo=GapType.AUSENTE,
                               descricao="O chamado nao informa: " + "; ".join(faltantes) + ".")]
        conflitos = [d.strip() for d in a.get("dados_conflitantes", []) if d.strip()]
        gaps = [*gaps, *(Gap(tipo=GapType.CONFLITANTE, descricao=f"O relato diverge dos dados do pedido: {c}")
                         for c in conflitos)]
        por_id = {r.id: r for r in trechos}
        regras = [RegraAplicada(regra=por_id[c["id"]], como_se_aplica=c["como_se_aplica"])
                  for c in a.get("regras_aplicadas", [])]
        if not regras:
            gaps = [*gaps, GAP_SEM_REGRA_APLICADA]
        status = TicketStatus(a["status_sugerido"])
        acoes = a.get("acoes_cliente", [])
        evidencias = [e for e in recuperados if e.chunk_id in citadas]
        problemas = incoerencias_do_parecer(status, gaps, acoes, n_regras=len(regras))
        # Fonte de prazo = TODA a politica da area vigente na data (nao so os trechos citados ou recuperados)
        # + o chamado. So as citadas era estrito demais: o modelo menciona o prazo de uma regra ao pedir um dado
        # ou ao dizer que ela nao se aplica.
        fontes_de_prazo = [r.texto for r in (vigentes or trechos)] + [
            str(v) for v in ticket.model_dump().values() if v]
        if inventados := prazos_nao_fundamentados(" ".join([a["conclusao"], *acoes]), fontes_de_prazo):
            problemas.append(f"prazo ou valor que nao esta na politica da area nem no chamado: {', '.join(inventados)}"
                             " (use so prazos e valores da politica ou do chamado, ou retire o numero)")
        if problemas:  # nunca contornar em silencio: vira ERRO com a causa registrada
            gaps = [*gaps, Gap(tipo=GapType.ERRO, descricao="Parecer incoerente do modelo: " + "; ".join(problemas))]
            status, acoes = TicketStatus.ERRO, []
        return Parecer(area=self.area, conclusao=a["conclusao"], status_sugerido=status, evidencias=evidencias,
                       regras_aplicadas=regras if status is not TicketStatus.ERRO else [], gaps=gaps,
                       acoes_cliente=acoes)


def build_area_agents(llm: LLMPort, retriever: RetrieverPort, k: int = 5, limiares: Limiares = LIMIARES,
                      politicas: PoliticaPort | None = None, k_politica: int = K_POLITICA) -> dict[Area, AreaAgent]:
    """Cinco subagentes independentes (prompt e recorte de politica proprios por area), compartilhando as portas.
    Sem `politicas`, o subagente declara que nao ha regra aplicada (lacuna) e nunca chega a RESOLVIDO."""
    return {a: AreaAgent(a, llm, retriever, k=k, limiares=limiares, politicas=politicas, k_politica=k_politica)
            for a in Area}
