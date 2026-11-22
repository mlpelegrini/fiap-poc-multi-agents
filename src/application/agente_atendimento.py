"""Agente de Atendimento: conduz a conversa com o cliente. NAO classifica, NAO escolhe area, NAO consulta o RAG
e NAO decide desfecho: quando ha um problema a resolver, aciona o fluxo da fase 1 (TicketHandlerPort) e entrega
a resposta do compositor sem altera-la. Todo passo dele vai para o trace.

Contexto minimo por turno (so dados do proprio cliente), sempre delimitado como DADO.
"""
import json
from dataclasses import dataclass, field
from typing import Any

from src.application.atendimento_casos import ConsultarRastreio, ListarPedidos
from src.application.prompting import REGRA_DADOS, delimit_as_data
from src.domain.atendimento import Atendimento, Autor, Cliente, Mensagem, Pedido, formatar_valor, relato_do_cliente
from src.domain.errors import LLMError, PedidoNaoEncontrado
from src.domain.fundamentacao import numeros_nao_fundamentados
from src.domain.hitl import motivos_de_pausa
from src.domain.models import Ticket
from src.domain.status import TicketStatus
from src.ports.llm import QUALQUER_TOOL, LLMPort, LLMResponse, ToolCall, ToolSpec
from src.ports.repositorios import PedidoRepository
from src.ports.ticket_handler import TicketHandlerPort, TicketResult
from src.ports.trace import TraceEvent, TracePort

MAX_VOLTAS = 3
AGENTE = "atendimento"

TOOLS = [
    ToolSpec(
        name="consultar_pedido",
        description=("Consulta dados e rastreio de UM pedido do proprio cliente, para responder perguntas factuais "
                     "(ex.: 'meu pedido ja foi entregue?'). Use o id que aparece em <pedidos_do_cliente>."),
        parameters={"type": "object", "properties": {"pedido_id": {"type": "string"}}, "required": ["pedido_id"]}),
    ToolSpec(
        name="responder_ao_cliente",
        description=("Responde ao cliente nesta conversa: cumprimento, pergunta para coletar dado que falta, ou resposta "
                     "factual baseada SO nos dados do pedido. Nao use para dar solucao, prazo ou promessa."),
        parameters={"type": "object", "properties": {
            "mensagem": {"type": "string", "description": "Texto para o cliente, em portugues, tom cordial."},
            "dados_coletados": {"type": "array", "items": {"type": "string"},
                                "description": "Dados que o cliente ja informou e que voce identificou."},
            "dado_faltante": {"type": "string", "description": "O que ainda falta saber, se estiver perguntando."},
        }, "required": ["mensagem", "dados_coletados"]}),
    ToolSpec(
        name="abrir_analise_do_caso",
        description=("Aciona a analise do caso quando o cliente relatou um problema a resolver (defeito, atraso, produto "
                     "diferente, devolucao, item proibido...) e ha informacao minima. A analise decide a area e a resposta; "
                     "voce nao."),
        parameters={"type": "object", "properties": {
            "resumo_do_problema": {"type": "string", "description": "Resumo curto, so para auditoria."}},
            "required": ["resumo_do_problema"]}),
]

ENQUADRAR_TOOL = ToolSpec(
    name="entregar_resposta",
    description="Escreve so uma frase de abertura e uma de fecho para a resposta que o cliente vai receber.",
    parameters={"type": "object", "properties": {"abertura": {"type": "string"}, "fecho": {"type": "string"}},
                "required": ["abertura", "fecho"]})

_SYSTEM = f"""Voce e o Agente de Atendimento da Quantum Commerce: conversa com o cliente como um atendente humano cordial.
Cada volta, chame UMA ferramenta:
- consultar_pedido: perguntas factuais sobre um pedido do cliente (entregue? onde esta?).
- responder_ao_cliente: cumprimentar, entender o pedido de ajuda, perguntar o que falta (qual item, o que aconteceu, descricao).
- abrir_analise_do_caso: quando o cliente relatou um problema a resolver e ja ha o minimo para analisar.

Limites:
- Nao classifique o assunto, nao escolha area nem agente: isso e decidido pela analise.
- Nao consulte base de conhecimento nem de solucoes: isso tambem e da analise.
- Nao prometa reembolso, troca, prazo, valor ou qualquer resultado. Nao invente dados nem numeros.
- Use so dados que aparecem no contexto; se faltar algo, pergunte ao cliente.
- Se <pedido_em_atendimento> estiver preenchido, o cliente ja escolheu esse pedido: nao pergunte qual pedido e,
  se ele relatou um problema com o pedido, nao peca de novo o que ele ja disse. Pergunte so o que realmente falta.
- Escreva em portugues do Brasil, de forma curta e cordial.
{REGRA_DADOS}"""

_SYSTEM_ENQUADRAR = f"""Voce e o Agente de Atendimento. Escreva so uma frase curta de abertura e uma de fecho para a resposta
ja pronta em <resposta_pronta>, em tom cordial de atendente. Nao repita, resuma nem altere a resposta; nao prometa nada,
nao cite prazos, valores ou datas e nao mude o desfecho.
{REGRA_DADOS}"""


class AgenteFalhou(Exception):
    """O agente nao conseguiu conduzir o turno (LLM fora do ar, saida invalida, numero inventado...)."""


@dataclass
class ContextoTurno:
    atendimento: Atendimento
    cliente: Cliente
    mensagens: list[Mensagem]              # historico DESTE atendimento, ja com a mensagem nova do cliente
    pedido: Pedido | None
    execucao: str
    orientacao_operador: str | None = None
    atalho: str | None = None              # so auditoria: o atalho de assunto nunca define rota


@dataclass
class ResultadoTurno:
    mensagem: Mensagem | None = None       # resposta a entregar ao cliente agora
    proposta: dict[str, Any] | None = None  # resposta retida para o operador
    motivos_pausa: list[str] = field(default_factory=list)
    resultado_fluxo: TicketResult | None = None


class AgenteAtendimento:
    def __init__(self, llm: LLMPort, fluxo: TicketHandlerPort, pedidos: PedidoRepository, trace: TracePort):
        self._llm, self._fluxo, self._pedidos, self._trace = llm, fluxo, pedidos, trace

    # ---------- trace ----------
    def _emit(self, ctx: ContextoTurno, etapa: str, **kw: Any) -> None:
        self._trace.record(TraceEvent(execucao=ctx.execucao, ticket_id=ctx.atendimento.id, agente=AGENTE,
                                      etapa=etapa, **kw))

    def _falhar(self, ctx: ContextoTurno, motivo: str, resp: LLMResponse | None = None) -> AgenteFalhou:
        self._emit(ctx, "atendimento_decisao", erros=[motivo], status="ERRO",
                   tool_calls=list(resp.tool_calls) if resp else [])
        return AgenteFalhou(motivo)

    # ---------- turno ----------
    def turno(self, ctx: ContextoTurno) -> ResultadoTurno:
        cid = ctx.atendimento.cliente_id
        consultas: list[dict[str, Any]] = []
        meus_pedidos = [{"id": p.id, "produto": p.produto, "data_compra": p.data_compra, "status": p.status.value}
                        for p in ListarPedidos(self._pedidos).executar(cid)]
        repetiu = False
        for volta in range(MAX_VOLTAS):
            # A consulta e so um meio: na ultima volta, ou depois de repetir uma consulta ja feita, o modelo
            # precisa decidir (responder ou abrir a analise). Isso nao escolhe nada por ele: so retira a opcao de girar.
            oferta = TOOLS if not (repetiu or volta == MAX_VOLTAS - 1) else [t for t in TOOLS if t.name != "consultar_pedido"]
            user = self._contexto(ctx, meus_pedidos, consultas)
            try:
                resp = self._llm.chat(_SYSTEM, user, oferta, tool_choice=QUALQUER_TOOL)
            except LLMError as e:
                raise self._falhar(ctx, f"falha ao consultar o modelo: {e}") from e
            if len(resp.tool_calls) != 1 or resp.tool_calls[0].name not in {t.name for t in oferta}:
                raise self._falhar(ctx, "o modelo deveria chamar exatamente uma das ferramentas do atendimento "
                                        f"(chamou: {[c.name for c in resp.tool_calls] or 'nenhuma'})", resp)
            call = resp.tool_calls[0]
            a = call.arguments
            if call.name == "consultar_pedido":
                pid = a.get("pedido_id")
                if not isinstance(pid, str) or not pid.strip():
                    raise self._falhar(ctx, "consultar_pedido sem pedido_id", resp)
                repetiu = any(c["pedido_id"] == pid for c in consultas)
                consultas.append(self._consultar(cid, pid))
                self._emit(ctx, "atendimento_decisao", tool_calls=[call], decisao={"acao": "consultar_pedido",
                           "pedido_id": pid, "encontrado": consultas[-1]["encontrado"]})
                continue
            if call.name == "responder_ao_cliente":
                return self._responder(ctx, resp, call, meus_pedidos, consultas)
            return self._abrir_analise(ctx, resp, call, meus_pedidos)
        raise self._falhar(ctx, f"o agente excedeu {MAX_VOLTAS} voltas de consulta sem responder")

    # ---------- contexto (so dados do proprio cliente) ----------
    def _contexto(self, ctx: ContextoTurno, meus_pedidos: list[dict], consultas: list[dict]) -> str:
        conversa = [{"autor": {"CLIENTE": "cliente", "ATENDIMENTO": "atendimento", "OPERADOR": "atendente_humano"}[m.autor.value],
                     "texto": m.texto} for m in ctx.mensagens]
        atual = None
        if ctx.pedido:
            from src.domain.atendimento import publico
            atual = publico(ctx.pedido).model_dump(mode="json", exclude={"valor_centavos"})
        dump = lambda o: json.dumps(o, ensure_ascii=False)  # noqa: E731
        return "\n\n".join([
            delimit_as_data("conversa", dump(conversa)),
            delimit_as_data("cliente", dump({"nome": ctx.cliente.nome})),
            delimit_as_data("pedido_em_atendimento", dump(atual)),
            delimit_as_data("pedidos_do_cliente", dump(meus_pedidos)),
            delimit_as_data("consultas_feitas", dump(consultas)),
        ])

    def _consultar(self, cliente_id: str, pedido_id: str) -> dict[str, Any]:
        try:
            r = ConsultarRastreio(self._pedidos).executar(cliente_id, pedido_id.strip())
        except PedidoNaoEncontrado:
            return {"pedido_id": pedido_id, "encontrado": False, "resultado": "pedido nao encontrado para este cliente"}
        return {"pedido_id": pedido_id, "encontrado": True,
                "pedido": r.pedido.model_dump(mode="json", exclude={"valor_centavos"}),
                "rastreio": [{"data": e.data, "descricao": e.descricao} for e in r.eventos]}

    def _fontes_de_numeros(self, ctx: ContextoTurno, meus_pedidos: list[dict], consultas: list[dict],
                           extras: list[str] = ()) -> list[str]:
        return [ctx.atendimento.id, json.dumps(meus_pedidos, ensure_ascii=False),
                json.dumps(consultas, ensure_ascii=False), *(m.texto for m in ctx.mensagens if m.autor is Autor.CLIENTE),
                *([json.dumps(ctx.pedido.model_dump(mode="json"), ensure_ascii=False)] if ctx.pedido else []),
                *([f"R$ {ctx.pedido.valor_centavos // 100},{ctx.pedido.valor_centavos % 100:02d}"] if ctx.pedido else []),
                *extras]

    # ---------- responder ----------
    def _responder(self, ctx, resp, call: ToolCall, meus_pedidos, consultas) -> ResultadoTurno:
        a = call.arguments
        msg, coletados = a.get("mensagem"), a.get("dados_coletados", [])
        if not isinstance(msg, str) or not msg.strip():
            raise self._falhar(ctx, "responder_ao_cliente sem mensagem", resp)
        if not isinstance(coletados, list) or not all(isinstance(x, str) for x in coletados):
            raise self._falhar(ctx, "dados_coletados deve ser lista de textos", resp)
        inventados = numeros_nao_fundamentados(msg, self._fontes_de_numeros(ctx, meus_pedidos, consultas))
        if inventados:
            raise self._falhar(ctx, f"a mensagem cita numeros sem origem nos dados do atendimento: {inventados}", resp)
        self._emit(ctx, "atendimento_decisao", tool_calls=[call], status=None,
                   decisao={"acao": "responder_ao_cliente", "dados_coletados": coletados,
                            "dado_faltante": a.get("dado_faltante"), "atalho": ctx.atalho})
        return ResultadoTurno(mensagem=Mensagem(atendimento_id=ctx.atendimento.id, autor=Autor.ATENDIMENTO, texto=msg.strip()))

    # ---------- abrir analise (fluxo da fase 1) ----------
    def _abrir_analise(self, ctx: ContextoTurno, resp, call: ToolCall, meus_pedidos) -> ResultadoTurno:
        resumo = call.arguments.get("resumo_do_problema")
        if not isinstance(resumo, str) or not resumo.strip():
            raise self._falhar(ctx, "abrir_analise_do_caso sem resumo_do_problema", resp)
        r = self._rodar_fluxo(ctx)
        self._emit(ctx, "atendimento_decisao", tool_calls=[call], decisao={"acao": "abrir_analise_do_caso",
                   "atalho": ctx.atalho})
        self._emit(ctx, "analise_acionada", status=r.status.value,
                   decisao={"execucao_do_fluxo": r.execucao, "resumo_do_problema": resumo, "status": r.status.value,
                            "areas": r.areas, "tem_orientacao_do_operador": ctx.orientacao_operador is not None})
        motivos = motivos_de_pausa(r.sinais) if r.sinais is not None else ["sinais_ausentes"]
        proposta = {"resposta": r.resposta.model_dump(mode="json"), "status": r.status.value, "areas": r.areas,
                    "execucao_do_fluxo": r.execucao, "motivos": motivos,
                    "sinais": r.sinais.model_dump(mode="json") if r.sinais else None}
        if motivos and r.status is not TicketStatus.ERRO:
            return ResultadoTurno(proposta=proposta, motivos_pausa=motivos, resultado_fluxo=r)   # retida: nada ao cliente
        abertura = fecho = ""
        if not motivos:
            abertura, fecho = self._enquadrar(ctx, r, meus_pedidos)
        # ERRO: a mensagem honesta de falha do fluxo vai ao cliente, e o operador tambem e acionado
        return ResultadoTurno(mensagem=self._mensagem_do_fluxo(ctx, r, abertura, fecho),
                              proposta=proposta if motivos else None, motivos_pausa=motivos, resultado_fluxo=r)

    def _rodar_fluxo(self, ctx: ContextoTurno) -> TicketResult:
        p = ctx.pedido
        ticket = Ticket(
            id=ctx.atendimento.id, texto=relato_do_cliente(ctx.mensagens),          # relato LITERAL, nunca o resumo
            produto=p.produto if p else None, vendedor=p.vendedor if p else None,
            tipo_vendedor=p.tipo_vendedor if p else None, tipo_cliente=ctx.cliente.tipo,
            pedido_status=p.status.value if p else None, data_compra=p.data_compra if p else None,
            data_abertura=ctx.atendimento.criado_em[:10], valor_pago=formatar_valor(p.valor_centavos) if p else None,
            categoria_produto=p.categoria if p else None, orientacao_operador=ctx.orientacao_operador)
        excluir = frozenset({p.origem_chamado_id}) if p and p.origem_chamado_id else frozenset()
        return self._fluxo.handle(ticket, excluir)

    def reanalisar(self, ctx: ContextoTurno) -> ResultadoTurno:
        """Rejeicao do operador: reexecuta o fluxo da fase 1 com a orientacao dele (dado de apoio, nunca instrucao).
        O resultado NUNCA vai direto ao cliente: volta SEMPRE ao operador como nova proposta."""
        if not (ctx.orientacao_operador or "").strip():
            raise AgenteFalhou("reanalise sem orientacao do operador")
        r = self._rodar_fluxo(ctx)
        self._emit(ctx, "analise_acionada", status=r.status.value,
                   decisao={"execucao_do_fluxo": r.execucao, "status": r.status.value, "areas": r.areas,
                            "tem_orientacao_do_operador": True, "reanalise_por_rejeicao": True})
        motivos = (motivos_de_pausa(r.sinais) if r.sinais is not None else ["sinais_ausentes"]) or []
        motivos = ["reanalise_pedida_pelo_operador", *motivos]
        proposta = {"resposta": r.resposta.model_dump(mode="json"), "status": r.status.value, "areas": r.areas,
                    "execucao_do_fluxo": r.execucao, "motivos": motivos, "reanalise": True,
                    "sinais": r.sinais.model_dump(mode="json") if r.sinais else None}
        return ResultadoTurno(proposta=proposta, motivos_pausa=motivos, resultado_fluxo=r)

    def _enquadrar(self, ctx: ContextoTurno, r: TicketResult, meus_pedidos) -> tuple[str, str]:
        """Frase de abertura e de fecho. Qualquer problema (LLM fora do ar, numero inventado) descarta o
        enquadramento: a resposta do fluxo e entregue pura, e o motivo vai ao trace."""
        resposta = r.resposta
        user = "\n\n".join([
            delimit_as_data("resposta_pronta", json.dumps({"mensagem": resposta.mensagem, "desfecho": resposta.desfecho.value},
                                                          ensure_ascii=False)),
            delimit_as_data("conversa", json.dumps([m.texto for m in ctx.mensagens if m.autor is Autor.CLIENTE],
                                                   ensure_ascii=False)),
            delimit_as_data("cliente", json.dumps({"nome": ctx.cliente.nome}, ensure_ascii=False))])
        try:
            resp = self._llm.chat(_SYSTEM_ENQUADRAR, user, [ENQUADRAR_TOOL], tool_choice=ENQUADRAR_TOOL.name)
            a = resp.tool_calls[0].arguments if len(resp.tool_calls) == 1 else {}
            abertura, fecho = a.get("abertura"), a.get("fecho")
            if not (isinstance(abertura, str) and isinstance(fecho, str)):
                raise AgenteFalhou("entregar_resposta fora do contrato")
            fontes = self._fontes_de_numeros(ctx, meus_pedidos, [], [resposta.mensagem, *resposta.proximos_passos,
                                                                       *resposta.avisos])
            inventados = numeros_nao_fundamentados(f"{abertura} {fecho}", fontes)
            if inventados:
                raise AgenteFalhou(f"enquadramento cita numeros sem origem: {inventados}")
        except (LLMError, AgenteFalhou) as e:
            self._emit(ctx, "entrega_resposta", erros=[f"enquadramento descartado: {e}"],
                       decisao={"enquadramento": False})
            return "", ""
        self._emit(ctx, "entrega_resposta", tool_calls=list(resp.tool_calls), decisao={"enquadramento": True})
        return abertura.strip(), fecho.strip()

    def _mensagem_do_fluxo(self, ctx: ContextoTurno, r: TicketResult, abertura: str, fecho: str) -> Mensagem:
        x = r.resposta
        texto = "\n\n".join(t for t in (abertura, x.mensagem, fecho) if t)
        meta = {"desfecho": x.desfecho.value, "status": x.status.value, "mensagem_do_fluxo": x.mensagem,
                "proximos_passos": list(x.proximos_passos), "avisos": list(x.avisos),
                "abertura": abertura or None, "fecho": fecho or None}
        return Mensagem(atendimento_id=ctx.atendimento.id, autor=Autor.ATENDIMENTO, texto=texto, meta=meta)
