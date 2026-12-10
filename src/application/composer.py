"""Compositor final: gera a resposta ao usuario com exatamente um dos tres desfechos.

O status NAO e inventado aqui: vem do dominio (pareceres + regras). So quando o classificador nao
chamou nenhuma tool o compositor escolhe, entre status permitidos, como seguir.
"""
import json
import re
from typing import Any

from pydantic import BaseModel, Field

from src.application.contexto import com_contexto
from src.application.prompting import REGRA_DADOS, delimit_as_data, feedback_de_validacao
from src.domain.errors import ComposerError, LLMError
from src.domain.models import Gap, Ticket
from src.domain.parecer import Parecer
from src.domain.resposta import RespostaUsuario, desfecho_para, vazamentos_na_mensagem
from src.domain.state import SEM_ROTA_STATUS, project_for_composer
from src.domain.status import TicketStatus
from src.ports.llm import LLMPort, ToolCall, ToolSpec

MAX_REPETICOES = 1  # uma nova tentativa com feedback da validacao; a segunda falha vira ComposerError

_PROPS = {
    "mensagem": {"type": "string", "description": "Resposta ao cliente em linguagem simples."},
    "proximos_passos": {"type": "array", "items": {"type": "string"},
                        "description": ("O que o cliente precisa enviar/fazer ou o proximo passo possivel. "
                                        "Obrigatorio (ao menos um) quando o status nao e RESOLVIDO.")},
}


def _avisos_prop(tipos: list[str]) -> dict[str, Any]:
    """Cada aviso declara QUAL lacuna explica; so os tipos presentes no caso sao oferecidos."""
    return {"type": "array",
            "items": {"type": "object", "required": ["lacuna", "texto"],
                      "properties": {"lacuna": {"type": "string", "enum": tipos,
                                                "description": "Tipo da lacuna que este aviso explica."},
                                     "texto": {"type": "string",
                                               "description": "Explicacao simples da lacuna ao cliente."}}},
            "description": "Um aviso por tipo de lacuna listado no contexto, cada um explicando aquela lacuna."}


def responder_tool(escolhe_status: bool, tipos_de_lacuna: list[str] | tuple[str, ...] = ()) -> ToolSpec:
    """O campo `status` so existe quando o dominio nao decidiu (caso sem rota): com status decidido a tool
    nao oferece o que o modelo poderia contradizer. Do mesmo modo, `avisos` so aceita as lacunas reais."""
    props, obrigatorios = dict(_PROPS), ["mensagem", "proximos_passos"]
    if tipos_de_lacuna:      # sem lacunas o campo nem existe: nao ha o que o modelo explicar (nem inventar)
        props["avisos"] = _avisos_prop(sorted(tipos_de_lacuna))
        obrigatorios.append("avisos")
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
  AGUARDANDO_CLIENTE (peca esclarecimento), IMPOSSIVEL (fora do escopo) ou ESCALADO_HUMANO. Suspeita de
  fraude ou golpe do vendedor (ex.: contato pedindo dados de cartao ou pagamento fora da plataforma) ou de
  produto falsificado e ESCALADO_HUMANO: um atendente precisa investigar o vendedor.
- Nunca mude o status quando ele ja estiver definido, e nao prometa o que a conclusao nao sustenta.
- Em 'avisos', explique ao cliente cada TIPO de lacuna listado no contexto (um aviso por tipo, indicando
  em 'lacuna' qual tipo ele explica). Nao esconda nenhuma e nao invente lacuna que nao esteja no contexto.
  Use a descricao da lacuna e este significado de cada tipo:
  ausente = falta um dado que o cliente pode informar;
  incompleto = a informacao disponivel e parcial, e a analise seguiu com essa ressalva;
  conflitante = informacoes que nao batem entre si (por exemplo, o assunto indicado e o relato, ou casos
    parecidos que apontam outro assunto);
  recuperacao_fraca = nao havia casos parecidos o bastante para embasar a analise;
  erro = uma parte do atendimento automatico realmente falhou.
  So fale em falha, erro ou problema tecnico do atendimento quando houver lacuna do tipo erro.
- Nao cite identificadores, nomes de arquivos, trechos de outros casos, notas de similaridade, nem termos
  tecnicos internos (RAG, ferramenta, subagente, prompt).
{REGRA_DADOS}"""


class ComposerResult(BaseModel):
    resposta: RespostaUsuario
    tool_calls: list[ToolCall] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)
    tentativas_invalidas: list[str] = Field(default_factory=list)  # motivos das tentativas recusadas (auditoria)


_ID_DE_CASO = re.compile(r"\bR\d{3,}\b")


def _motivo_sem_dado_interno(erro: ComposerError) -> str:
    """O feedback diz o que foi violado, mas nunca devolve ao modelo o id/trecho interno que ele vazou."""
    msg = _ID_DE_CASO.sub("outro caso", str(erro))
    if "vazamento" in msg:
        return ("a resposta contem dado interno ou reproduz trecho de outro caso; reescreva com suas proprias "
                "palavras, sem identificadores, sem copiar trechos e sem termos tecnicos")
    return msg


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
        tipos = {g.tipo.value for p in pareceres for g in p.gaps} | {g.tipo.value for g in gaps_roteamento}
        tool = responder_tool(status is None, sorted(tipos))
        recusadas: list[str] = []
        calls: list[ToolCall] = []
        for tentativa in range(1 + MAX_REPETICOES):
            pedido = user + (feedback_de_validacao(recusadas[-1], RESPONDER_TOOL.name) if recusadas else "")
            try:
                resp = self._llm.chat(com_contexto(_SYSTEM, ticket), pedido, [tool],
                                      tool_choice=RESPONDER_TOOL.name)
            except LLMError as e:  # falha de infraestrutura: nao se repete
                raise ComposerError(f"falha ao consultar o modelo: {e}", calls) from e
            calls += resp.tool_calls
            try:
                r = self._validar(resp, ticket, pareceres, status, gaps_roteamento)
            except ComposerError as e:
                if tentativa == MAX_REPETICOES:
                    anteriores = f" (tentativa anterior recusada: {recusadas[0]})" if recusadas else ""
                    raise ComposerError(f"{e}{anteriores}", calls) from e
                recusadas.append(_motivo_sem_dado_interno(e))
                continue
            return r.model_copy(update={"tool_calls": calls, "tentativas_invalidas": recusadas})
        raise AssertionError("inalcancavel")  # o laco sempre retorna ou levanta na ultima tentativa

    def _validar(self, resp: Any, ticket: Ticket, pareceres: list[Parecer], status: TicketStatus | None,
                 gaps_roteamento: list[Gap]) -> ComposerResult:
        if len(resp.tool_calls) != 1 or resp.tool_calls[0].name != RESPONDER_TOOL.name:
            raise ComposerError("o modelo deveria chamar exatamente uma vez responder_cliente")
        a = resp.tool_calls[0].arguments
        mensagem = a.get("mensagem")
        if not isinstance(mensagem, str) or not mensagem.strip():
            raise ComposerError("mensagem ausente ou vazia")
        if not isinstance(a.get("proximos_passos"), list) or not all(isinstance(x, str) for x in a["proximos_passos"]):
            raise ComposerError("campo proximos_passos deve ser lista de textos")

        final = self._status_final(status, a.get("status"))
        if final is not TicketStatus.RESOLVIDO and not any(p.strip() for p in a["proximos_passos"]):
            raise ComposerError(f"proximos_passos vazio: com status {final.value} o cliente precisa de ao menos um "
                                "proximo passo (o que enviar, o que fazer ou o caminho disponivel)")
        presentes = {g.tipo.value for p in pareceres for g in p.gaps} | {g.tipo.value for g in gaps_roteamento}
        explicados = self._avisos(a.get("avisos", []), presentes)
        if vazados := vazamentos_na_mensagem(
                " ".join([mensagem, *a["proximos_passos"], *explicados]), pareceres,
                " ".join(filter(None, [ticket.texto, ticket.produto, ticket.vendedor]))):
            raise ComposerError("vazamento de dados internos na resposta: " + "; ".join(vazados))
        try:
            resposta = RespostaUsuario(
                status=final, desfecho=desfecho_para(final), mensagem=mensagem.strip(),
                proximos_passos=a["proximos_passos"], avisos=explicados,
                fontes=list(dict.fromkeys([*(e.fonte for p in pareceres for e in p.evidencias),
                                           *(r.fonte for p in pareceres for r in p.regras_aplicadas)])))
        except ValueError as e:
            raise ComposerError(f"resposta incoerente: {e}") from e
        return ComposerResult(resposta=resposta, tool_calls=resp.tool_calls, raw=resp.raw)

    @staticmethod
    def _avisos(avisos: Any, presentes: set[str]) -> list[str]:
        """Cada aviso declara a lacuna que explica: ela tem de existir no caso (nada de 'falha' sem erro real)
        e toda lacuna presente tem de ser explicada. Ao cliente seguem so os textos."""
        if not isinstance(avisos, list) or not all(
                isinstance(x, dict) and isinstance(x.get("lacuna"), str)
                and isinstance(x.get("texto"), str) and x["texto"].strip() for x in avisos):
            raise ComposerError("campo avisos deve ser lista de objetos {lacuna, texto} com texto preenchido")
        if inexistentes := sorted({x["lacuna"] for x in avisos} - presentes):
            existentes = ", ".join(sorted(presentes)) or "nenhuma"
            raise ComposerError(f"avisos sobre lacuna que nao existe neste caso ({', '.join(inexistentes)}); "
                                f"lacunas do caso: {existentes}")
        if faltando := sorted(presentes - {x["lacuna"] for x in avisos}):
            # lista TODAS as exigidas: so a faltante fazia a nova tentativa trocar uma omissao por outra (R00042)
            raise ComposerError(f"avisos insuficientes: falta explicar a(s) lacuna(s) {', '.join(faltando)}; "
                                f"a resposta precisa de um aviso para cada uma destas: {', '.join(sorted(presentes))}")
        return [x["texto"].strip() for x in avisos]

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
