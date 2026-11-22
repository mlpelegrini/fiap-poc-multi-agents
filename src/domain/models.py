from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

CSV_NOME = "chamados-200.csv"


class GapType(str, Enum):
    AUSENTE = "ausente"
    INCOMPLETO = "incompleto"
    CONFLITANTE = "conflitante"
    RECUPERACAO_FRACA = "recuperacao_fraca"
    ERRO = "erro"


class Gap(BaseModel):
    model_config = ConfigDict(frozen=True)
    tipo: GapType
    descricao: str


class Evidence(BaseModel):
    """Trecho recuperado do RAG, sempre com fonte rastreavel."""
    model_config = ConfigDict(frozen=True)
    chunk_id: str
    linha_csv: int = Field(ge=2)  # linha 1 e o cabecalho
    score: float = Field(ge=0.0, le=1.0)
    texto: str
    classe: str

    @property
    def fonte(self) -> str:
        return f"{CSV_NOME}:{self.chunk_id} (linha {self.linha_csv})"


class Ticket(BaseModel):
    """Dados de entrada. Todo o texto e tratado como DADO, nunca como instrucao."""
    model_config = ConfigDict(frozen=True)
    id: str = Field(min_length=1)
    texto: str
    produto: str | None = None
    tipo_cliente: str | None = None
    vendedor: str | None = None
    tipo_vendedor: str | None = None
    categoria_informada: str | None = None
    # Fase 2 (opcionais): contexto do pedido (dado do sistema) e orientacao de um operador humano (dado de apoio).
    pedido_status: str | None = None
    data_compra: str | None = None
    orientacao_operador: str | None = None

    @field_validator("id", "texto")
    @classmethod
    def _nao_vazio(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("campo obrigatorio vazio")
        return v


class Chamado(BaseModel):
    """Registro da base de conhecimento (um chamado passado). Rotulo e metadado, nao texto indexado."""
    model_config = ConfigDict(frozen=True)
    id: str
    linha_csv: int = Field(ge=2)
    texto: str
    produto: str
    categoria_produto: str
    vendedor: str
    tipo_vendedor: str
    tipo_cliente: str
    classe: str
    categoria_informada: str

    def conteudo_indexado(self) -> str:
        """So o relato. O nome do produto agrupava por produto (cada um aparece em 3 a 5 classes), nao por
        tipo de problema: medido em leave-one-out, o vizinho mais proximo acertava a classe em 58% com ele e
        em 93% sem ele. Nomes de produto citados no relato continuam no texto."""
        return self.texto

    def como_evidencia(self, score: float) -> Evidence:
        return Evidence(chunk_id=self.id, linha_csv=self.linha_csv, score=score,
                        texto=self.texto, classe=self.classe)
