"""Classificador: o LLM decide a rota chamando uma (ou mais) das cinco tools.

Nao ha regras de palavra-chave, if/else de roteamento nem rota padrao neste modulo.
"""
import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from src.application.prompting import REGRA_DADOS, delimit_as_data, feedback_de_validacao
from src.domain.area import Area
from src.domain.errors import ClassificationError
from src.domain.models import Ticket
from src.domain.routing import AreaChoice, RoutingDecision
from src.domain.state import project_for_classifier
from src.ports.llm import LLMPort, ToolCall, ToolSpec

_DESCRICOES: dict[Area, str] = {
    Area.ARTIGO_PROIBIDO: (
        "Chame quando o chamado trata de produto, anuncio ou conteudo cuja comercializacao nao e permitida "
        "na plataforma (item ilegal, controlado ou vedado, ofertas para negociar fora da plataforma)."),
    Area.DEVOLUCAO_RESSARCIMENTO: (
        "Chame quando o foco e devolver ou cancelar uma compra, ou receber dinheiro/credito de volta: "
        "reembolso, estorno, cobranca indevida ou em duplicidade, valor devolvido incorreto, prazo de arrependimento."),
    Area.DIVERGENTE: (
        "Chame quando o produto recebido e diferente do anunciado ou do pedido: item, modelo, cor, versao ou "
        "quantidade errados, caracteristicas ou estado diferentes do descrito (ex.: anunciado como novo)."),
    Area.DEFEITO: (
        "Chame quando o produto recebido apresenta defeito, avaria ou mau funcionamento: nao liga, quebrou, "
        "parou de funcionar, veio danificado ou com falha de fabricacao."),
    Area.ENTREGA: (
        "Chame quando o problema e a entrega: atraso, pedido nao entregue, extravio, rastreio parado, "
        "entrega no endereco errado ou incompleta."),
}

_PARAMETROS = {
    "type": "object",
    "properties": {
        "confianca": {"type": "number", "minimum": 0, "maximum": 1,
                      "description": "Sua confianca (0 a 1) de que esta area cobre o chamado."},
        "justificativa": {"type": "string",
                          "description": "Por que esta area se aplica, em uma ou duas frases."},
        "precisa_escalar": {"type": "boolean",
                            "description": "true se, mesmo nesta area, um atendente humano deve assumir."},
    },
    "required": ["confianca", "justificativa"],
}


def classifier_tools() -> list[ToolSpec]:
    return [ToolSpec(name=a.value, description=_DESCRICOES[a], parameters=_PARAMETROS) for a in Area]


_SYSTEM = (
    "Voce e o classificador de um atendimento de e-commerce. Leia o chamado e decida, chamando "
    "ferramentas, qual(is) area(s) de negocio devem tratar o caso. Cada ferramenta e uma area.\n"
    "- Se o caso envolver mais de uma area, chame uma ferramenta para cada area.\n"
    "- Se nenhuma area se aplicar, ou faltar informacao para decidir, nao chame ferramenta: responda em "
    "texto, em linguagem simples, o que precisa ser esclarecido ou por que o caso foge do escopo.\n"
    "- Informe sua confianca real; use precisa_escalar quando um humano deveria assumir.\n"
    "- Suspeita de fraude ou golpe do vendedor exige humano: marque precisa_escalar=true em toda area "
    "chamada. Exemplos: caixa vazia ou com objeto sem valor no lugar do produto (tijolo, papelao, pedra), "
    "vendedor pedindo dados de cartao, senha ou pagamento fora da plataforma, vendedor que some com o "
    "dinheiro, cliente pedindo bloqueio da loja por golpe. Tambem suspeita de produto falsificado. Se nenhuma "
    "area se aplicar a uma suspeita dessas, responda em texto dizendo que o caso sera encaminhado a um "
    "atendente.\n"
    + REGRA_DADOS
)


MAX_REPETICOES = 1  # uma nova tentativa com feedback da validacao; a segunda falha vira ClassificationError


class ClassificationResult(BaseModel):
    decision: RoutingDecision
    tool_calls: list[ToolCall] = Field(default_factory=list)  # tool_use de todas as tentativas, para o trace
    raw: dict[str, Any] = Field(default_factory=dict)
    tentativas_invalidas: list[str] = Field(default_factory=list)  # motivos das tentativas recusadas (auditoria)


def _motivo(e: Exception) -> str:
    """Motivo legivel para o feedback (sem o texto tecnico do pydantic)."""
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, err['loc'])) or 'chamada'}: {err['msg']}" for err in e.errors())
    return str(e)


class _Recusada(Exception):
    pass


class Classifier:
    def __init__(self, llm: LLMPort):
        self._llm = llm
        self._tools = classifier_tools()

    def classify(self, ticket: Ticket) -> ClassificationResult:
        user = delimit_as_data("ticket_data", json.dumps(project_for_classifier(ticket), ensure_ascii=False))
        recusadas: list[str] = []
        calls: list[ToolCall] = []
        for tentativa in range(1 + MAX_REPETICOES):
            pedido = user + (feedback_de_validacao(recusadas[-1], "a(s) ferramenta(s) de area") if recusadas else "")
            resp = self._llm.chat(_SYSTEM, pedido, self._tools)  # LLMError (infraestrutura) nao se repete
            calls += resp.tool_calls
            try:
                decision = self._decidir(resp)
            except _Recusada as e:
                if tentativa == MAX_REPETICOES:
                    anteriores = f" (tentativa anterior recusada: {recusadas[0]})" if recusadas else ""
                    raise ClassificationError(f"{e}{anteriores}", calls) from e.__cause__
                recusadas.append(str(e))
                continue
            return ClassificationResult(decision=decision, tool_calls=calls, raw=resp.raw,
                                        tentativas_invalidas=recusadas)
        raise AssertionError("inalcancavel")  # o laco sempre retorna ou levanta na ultima tentativa

    @staticmethod
    def _decidir(resp: Any) -> RoutingDecision:
        escolhas: list[AreaChoice] = []
        for tc in resp.tool_calls:
            try:
                escolhas.append(AreaChoice(area=Area(tc.name), **tc.arguments))
            except (ValueError, TypeError) as e:  # ValidationError e subclasse de ValueError
                raise _Recusada(f"tool_use invalido do modelo ({tc.name}): {_motivo(e)}") from e
        try:
            return RoutingDecision(escolhas=escolhas, mensagem_modelo=resp.text)
        except ValueError as e:
            raise _Recusada(f"decisao de roteamento invalida: {_motivo(e)}") from e
