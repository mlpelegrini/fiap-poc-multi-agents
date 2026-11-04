"""Compositor final: gera a resposta ao usuario com exatamente um dos tres desfechos.

O status NAO e inventado aqui: vem do dominio (pareceres + regras). So quando o classificador nao
chamou nenhuma tool o compositor escolhe, entre status permitidos, como seguir.
"""
import json
from typing import Any

from pydantic import BaseModel, Field

from src.application.prompting import REGRA_DADOS, delimit_as_data
from src.domain.errors import ComposerError, LLMError
from src.domain.models import Gap, Ticket
from src.domain.parecer import Parecer
from src.domain.resposta import RespostaUsuario, desfecho_para, vazamentos_na_mensagem
from src.application.contexto import com_contexto
from src.domain.state import SEM_ROTA_STATUS, project_for_composer
from src.domain.status import TicketStatus
from src.ports.llm import LLMPort, ToolCall, ToolSpec

_PROPS = {
    "mensagem": {"type": "string", "description": "Resposta ao cliente em linguagem simples."},
    "proximos_passos": {"type": "array", "items": {"type": "string"},
                        "description": "O que o cliente precisa enviar/fazer ou o proximo passo possivel."},
    "avisos": {"type": "array", "items": {"type": "string"},
               "description": "Uma frase simples por tipo de lacuna informada, explicando-a ao cliente."},
}


def responder_tool(escolhe_status: bool) -> ToolSpec:
    """O campo `status` so existe quando o dominio nao decidiu (caso sem rota): com status decidido a tool
    nao oferece o que o modelo poderia contradizer."""
    props = dict(_PROPS)
    obrigatorios = ["mensagem", "proximos_passos", "avisos"]
    if escolhe_status:       # primeiro e obrigatorio: e a decisao que cabe ao modelo neste caso
        props = {"status": {"type": "string", "enum": sorted(s.value for s in SEM_ROTA_STATUS),
                            "description": "Obrigatorio. Como seguir este atendimento sem area definida."}, **props}
        obrigatorios = ["status", *obrigatorios]
    return ToolSpec(name="responder_cliente", description="Entrega a resposta final ao cliente. Chame exatamente uma vez.",
                    parameters={"type": "object", "properties": props, "required": obrigatorios})


RESPONDER_TOOL = responder_tool(escolhe_status=False)

_SYSTEM = f"""Voce escreve a resposta final de um atendimento de e-commerce para o cliente.
Receba o contexto do atendimento (<contexto_do_atendimento>) e responda chamando responder_cliente.

Regras:
- Escreva em portugues simples, cordial e direto, sem jargao interno.
- A resposta tem exatamente UM desfecho, definido pelo campo status do contexto:
  RESOLVIDO = apresente a solucao; AGUARDANDO_CLIENTE = diga claramente o que o cliente precisa enviar ou
  fazer; IMPOSSIVEL, ESCALADO_HUMANO ou ERRO = explique a razao de nao ser possivel seguir agora e o
  proximo passo possivel (por exemplo, atendimento humano ou tentar novamente).
- Se o status for A_DECIDIR, o classificador nao encontrou uma area: informe em 'status' a escolha entre
  AGUARDANDO_CLIENTE (peca esclarecimento), IMPOSSIVEL (fora do escopo) ou ESCALADO_HUMANO.
- Nunca mude o status quando ele ja estiver definido, e nao prometa o que a conclusao nao sustenta.
- Em 'avisos', explique ao cliente, em frase simples, cada TIPO de lacuna listado em lacunas (por exemplo:
  faltou informacao, nao ficou claro o assunto, o parecer se baseia em casos parecidos e nao em regras
  formais, houve uma falha). Nao esconda nenhuma.
- Nao cite identificadores, nomes de arquivos, trechos de outros casos, notas de similaridade, nem termos
  tecnicos internos (RAG, ferramenta, subagente, prompt).
{REGRA_DADOS}"""


class ComposerResult(BaseModel):
    resposta: RespostaUsuario
    tool_calls: list[ToolCall] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class Composer:
    def __init__(self, llm: LLMPort):
        self._llm = llm

    def compor(self, ticket: Ticket, pareceres: list[Parecer], status: TicketStatus | None,
               gaps_roteamento: list[Gap], mensagem_modelo: str | None) -> ComposerResult:
        contexto = project_for_composer(ticket, pareceres, status)
        contexto["lacunas_do_roteamento"] = [
            {"tipo": g.tipo.value, "descricao": g.descricao} for g in gaps_roteamento]
        if status is None:
            contexto["mensagem_do_classificador"] = mensagem_modelo
        user = delimit_as_data("contexto_do_atendimento", json.dumps(contexto, ensure_ascii=False))
        try:
            resp = self._llm.chat(com_contexto(_SYSTEM, ticket), user, [responder_tool(status is None)], tool_choice=RESPONDER_TOOL.name)
        except LLMError as e:
            raise ComposerError(f"falha ao consultar o modelo: {e}") from e

        try:
            return self._validar(resp, ticket, pareceres, status, gaps_roteamento)
        except ComposerError as e:
            if not e.tool_calls:          # a auditoria precisa ver o que o modelo devolveu e foi recusado
                e.tool_calls = list(resp.tool_calls)
            raise

    def _validar(self, resp: Any, ticket: Ticket, pareceres: list[Parecer], status: TicketStatus | None,
                 gaps_roteamento: list[Gap]) -> ComposerResult:
        if len(resp.tool_calls) != 1 or resp.tool_calls[0].name != RESPONDER_TOOL.name:
            raise ComposerError("o modelo deveria chamar exatamente uma vez responder_cliente")
        a = resp.tool_calls[0].arguments
        mensagem = a.get("mensagem")
        if not isinstance(mensagem, str) or not mensagem.strip():
            raise ComposerError("mensagem ausente ou vazia")
        for campo in ("proximos_passos", "avisos"):
            if not isinstance(a.get(campo), list) or not all(isinstance(x, str) for x in a[campo]):
                raise ComposerError(f"campo {campo} deve ser lista de textos")

        final = self._status_final(status, a.get("status"))
        todas = [g for p in pareceres for g in p.gaps] + gaps_roteamento
        exigidos = len({g.tipo for g in todas})
        explicados = [x for x in a["avisos"] if x.strip()]
        if len(explicados) < exigidos:
            raise ComposerError(
                f"avisos insuficientes: {exigidos} tipo(s) de lacuna a explicar, {len(explicados)} explicado(s)")
        if vazados := vazamentos_na_mensagem(
                " ".join([mensagem, *a["proximos_passos"], *explicados]), pareceres,
                " ".join(filter(None, [ticket.texto, ticket.produto, ticket.vendedor]))):
            raise ComposerError("vazamento de dados internos na resposta: " + "; ".join(vazados))
        try:
            resposta = RespostaUsuario(
                status=final, desfecho=desfecho_para(final), mensagem=mensagem.strip(),
                proximos_passos=a["proximos_passos"], avisos=explicados,
                fontes=list(dict.fromkeys(e.fonte for p in pareceres for e in p.evidencias)))
        except ValueError as e:
            raise ComposerError(f"resposta incoerente: {e}") from e
        return ComposerResult(resposta=resposta, tool_calls=resp.tool_calls, raw=resp.raw)

    @staticmethod
    def _status_final(decidido: TicketStatus | None, do_modelo: Any) -> TicketStatus:
        if decidido is not None:
            if do_modelo is not None and do_modelo != decidido.value:
                raise ComposerError(f"o modelo tentou mudar o status ja decidido ({decidido.value} -> {do_modelo})")
            return decidido
        try:
            escolhido = TicketStatus(do_modelo)
        except ValueError:
            raise ComposerError(f"status invalido para caso sem rota: {do_modelo!r}") from None
        if escolhido not in SEM_ROTA_STATUS:
            raise ComposerError(f"status {escolhido.value} nao permitido para caso sem rota")
        return escolhido
