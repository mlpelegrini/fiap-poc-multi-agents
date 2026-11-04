"""Dominio da fase 2: cliente, pedido, atendimento (conversa), mensagens e acoes do operador.

Tres status independentes:
- Pedido (`StatusPedido`): vem da seed; o fluxo nunca o altera.
- Ticket (`TicketStatus`, fase 1): resultado de UM turno de analise.
- Atendimento (`StatusAtendimento`): a conversa; derivado do que acontece nela.
"""
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


class StatusPedido(str, Enum):
    ENTREGUE = "ENTREGUE"
    AGUARDANDO_ENTREGA = "AGUARDANDO_ENTREGA"


class StatusAtendimento(str, Enum):
    ABERTO = "ABERTO"
    EM_PROCESSAMENTO = "EM_PROCESSAMENTO"
    AGUARDANDO_OPERADOR = "AGUARDANDO_OPERADOR"
    RESPONDIDO = "RESPONDIDO"
    ENCERRADO = "ENCERRADO"


class Modo(str, Enum):
    AUTOMATICO = "AUTOMATICO"
    OPERADOR = "OPERADOR"


class Autor(str, Enum):
    CLIENTE = "CLIENTE"
    ATENDIMENTO = "ATENDIMENTO"
    OPERADOR = "OPERADOR"


class TipoAcao(str, Enum):
    APROVAR = "APROVAR"
    EDITAR = "EDITAR"
    REJEITAR = "REJEITAR"
    ASSUMIR = "ASSUMIR"
    RESPONDER = "RESPONDER"
    DEVOLVER = "DEVOLVER"
    ENCERRAR = "ENCERRAR"


class TransicaoInvalida(Exception):
    pass


S = StatusAtendimento
_TRANSICOES: dict[S, frozenset[S]] = {
    S.ABERTO: frozenset({S.EM_PROCESSAMENTO, S.ENCERRADO}),
    S.EM_PROCESSAMENTO: frozenset({S.RESPONDIDO, S.AGUARDANDO_OPERADOR, S.ENCERRADO}),
    S.AGUARDANDO_OPERADOR: frozenset({S.RESPONDIDO, S.EM_PROCESSAMENTO, S.ENCERRADO}),
    S.RESPONDIDO: frozenset({S.EM_PROCESSAMENTO, S.ENCERRADO}),
    S.ENCERRADO: frozenset({S.ABERTO}),
}


class Cliente(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    nome: str
    tipo: str = "padrao"


class Pedido(BaseModel):
    """`origem_chamado_id` e interno (seed): nunca exposto ao cliente nem ao agente; serve para excluir o
    proprio chamado da base do RAG."""
    model_config = ConfigDict(frozen=True)
    id: str
    cliente_id: str
    produto: str
    valor_centavos: int = Field(ge=0)
    data_compra: str
    status: StatusPedido
    vendedor: str | None = None
    tipo_vendedor: str | None = None
    categoria: str | None = None
    origem_chamado_id: str | None = None

    def pertence_a(self, cliente_id: str) -> bool:
        return self.cliente_id == cliente_id


class Atendimento(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    cliente_id: str
    pedido_id: str | None = None
    status: StatusAtendimento = StatusAtendimento.ABERTO
    modo: Modo = Modo.AUTOMATICO
    operador_id: str | None = None
    versao: int = 1
    criado_em: str = Field(default_factory=_agora)
    atualizado_em: str = Field(default_factory=_agora)

    def transitar(self, novo: StatusAtendimento) -> "Atendimento":
        if novo not in _TRANSICOES[self.status]:
            raise TransicaoInvalida(f"transicao {self.status.value} -> {novo.value} nao permitida")
        return self.model_copy(update={"status": novo, "versao": self.versao + 1, "atualizado_em": _agora()})

    def assumir(self, operador: str) -> "Atendimento":
        if self.status is S.ENCERRADO:
            raise TransicaoInvalida("atendimento ENCERRADO nao pode ser assumido")
        return self.model_copy(update={"modo": Modo.OPERADOR, "operador_id": operador,
                                       "versao": self.versao + 1, "atualizado_em": _agora()})

    def registrar_atividade(self) -> "Atendimento":
        """Nova versao sem mudar status nem modo (ex.: o operador respondeu e o atendimento ja estava RESPONDIDO)."""
        return self.model_copy(update={"versao": self.versao + 1, "atualizado_em": _agora()})

    def devolver_ao_sistema(self) -> "Atendimento":
        return self.model_copy(update={"modo": Modo.AUTOMATICO, "operador_id": None,
                                       "versao": self.versao + 1, "atualizado_em": _agora()})


def novo_protocolo() -> str:
    """Protocolo legivel; a unicidade e garantida pelo repositorio (UNIQUE + nova tentativa)."""
    return f"QC-{datetime.now(timezone.utc):%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"


class Mensagem(BaseModel):
    model_config = ConfigDict(frozen=True)
    atendimento_id: str
    autor: Autor
    texto: str
    criado_em: str = Field(default_factory=_agora)
    id: int | None = None
    meta: dict[str, Any] | None = None     # ex.: desfecho estruturado da resposta do fluxo

    @field_validator("texto")
    @classmethod
    def _nao_vazio(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("mensagem vazia")
        return v


def relato_do_cliente(mensagens: list[Mensagem]) -> str:
    """Relato do fluxo = concatenacao LITERAL das mensagens do cliente (nunca resumo do LLM)."""
    return "\n".join(m.texto for m in mensagens if m.autor is Autor.CLIENTE)


class AcaoOperador(BaseModel):
    """Toda acao fica no trace com autor, horario, justificativa e, se editou, o original preservado."""
    model_config = ConfigDict(frozen=True)
    atendimento_id: str
    operador: str
    tipo: TipoAcao
    justificativa: str
    original: dict[str, Any] | None = None
    editado: dict[str, Any] | None = None
    orientacao: str | None = None
    criado_em: str = Field(default_factory=_agora)

    @model_validator(mode="after")
    def _valida(self):
        if not self.justificativa.strip():
            raise ValueError("justificativa obrigatoria")
        if self.tipo is TipoAcao.EDITAR:
            if self.original is None or self.editado is None:
                raise ValueError("edicao exige a versao original e a editada")
        elif self.editado is not None:
            raise ValueError("so a acao EDITAR carrega versao editada")
        if self.tipo is TipoAcao.REJEITAR and not (self.orientacao or "").strip():
            raise ValueError("rejeitar exige orientacao para o fluxo")
        return self


class EventoRastreio(BaseModel):
    """Evento de rastreio do pedido (dado ficticio da seed)."""
    model_config = ConfigDict(frozen=True)
    pedido_id: str
    data: str
    descricao: str


def formatar_valor(centavos: int) -> str:
    reais, cent = divmod(centavos, 100)
    return f"R$ {reais:,}".replace(",", ".") + f",{cent:02d}"


class PedidoPublico(BaseModel):
    """O que o cliente (e o Agente de Atendimento) podem ver de um pedido: sem campos internos da seed."""
    model_config = ConfigDict(frozen=True)
    id: str
    produto: str
    valor_centavos: int
    valor: str
    data_compra: str
    status: StatusPedido
    vendedor: str | None = None


def publico(p: Pedido) -> PedidoPublico:
    return PedidoPublico(id=p.id, produto=p.produto, valor_centavos=p.valor_centavos, valor=formatar_valor(p.valor_centavos),
                         data_compra=p.data_compra, status=p.status, vendedor=p.vendedor)


class EstadoProposta(str, Enum):
    PENDENTE = "PENDENTE"
    APROVADA = "APROVADA"
    EDITADA = "EDITADA"
    REJEITADA = "REJEITADA"
    SUBSTITUIDA = "SUBSTITUIDA"


class Proposta(BaseModel):
    """Resposta do fluxo RETIDA para o operador (nao chegou ao cliente). `conteudo` guarda a resposta original,
    os motivos da pausa e, se houve falha, o erro; nada disso e apagado quando o operador age."""
    model_config = ConfigDict(frozen=True)
    atendimento_id: str
    execucao: str
    conteudo: dict[str, Any]
    estado: EstadoProposta = EstadoProposta.PENDENTE
    criado_em: str = Field(default_factory=_agora)
    id: int | None = None
