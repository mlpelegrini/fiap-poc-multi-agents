"""Resposta ao usuario: linguagem clara, um dos tres desfechos, sem dados internos."""
import re
import unicodedata
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.domain.parecer import Parecer
from src.domain.status import TicketStatus


class Desfecho(str, Enum):
    SOLUCAO = "SOLUCAO"                    # (a) solucao do ticket
    INSTRUCOES = "INSTRUCOES"              # (b) o que o cliente precisa enviar/fazer
    IMPOSSIBILIDADE = "IMPOSSIBILIDADE"    # (c) razao da impossibilidade e proximo passo possivel


def desfecho_para(status: TicketStatus) -> Desfecho:
    if status is TicketStatus.RESOLVIDO:
        return Desfecho.SOLUCAO
    if status is TicketStatus.AGUARDANDO_CLIENTE:
        return Desfecho.INSTRUCOES
    if status.is_final:
        return Desfecho.IMPOSSIBILIDADE
    raise ValueError(f"status {status.value} nao e final: nao ha desfecho")


class RespostaUsuario(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: TicketStatus
    desfecho: Desfecho
    mensagem: str
    proximos_passos: list[str] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)   # lacunas explicadas em linguagem simples
    fontes: list[str] = Field(default_factory=list)   # so para auditoria/trace; nao vao no texto

    @model_validator(mode="after")
    def _valida(self):
        if self.desfecho is not desfecho_para(self.status):
            raise ValueError(f"desfecho {self.desfecho.value} incoerente com o status {self.status.value}")
        if not self.mensagem.strip():
            raise ValueError("mensagem vazia")
        if self.status is not TicketStatus.RESOLVIDO and not any(p.strip() for p in self.proximos_passos):
            raise ValueError("e obrigatorio indicar o proximo passo quando o chamado nao esta resolvido")
        return self


_JARGAO = ("rag", "embedding", "embeddings", "tool_use", "subagente", "emitir_parecer", "responder_cliente",
           "ticket_data", "casos_anteriores", "lacunas_detectadas", "chunk", "prompt", "score")
_SHINGLE = 10  # palavras seguidas copiadas de um trecho cru (6 a 8 so coincidiam por fraseado comum; ver testes)


def _norm(texto: str) -> str:
    s = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


_TOLERANCIA = 3   # palavras de um trecho copiado que podem nao vir do cliente antes de contar como copia


def _janelas(palavras: list[str]) -> set[str]:
    return {" ".join(palavras[i:i + _SHINGLE]) for i in range(len(palavras) - _SHINGLE + 1)}


def _copia_de_outro_caso(palavras_msg: list[str], trecho_caso: list[str], do_cliente: set[str]) -> bool:
    """Ha copia se a mensagem repete >= _SHINGLE palavras seguidas do trecho E ao menos _TOLERANCIA palavras
    desse trecho comum nao vieram do proprio cliente (nome de produto e frases dele nao sao vazamento)."""
    do_caso = _janelas(trecho_caso)
    em_trecho = [False] * len(palavras_msg)
    cobertas = [False] * len(palavras_msg)
    for i in range(len(palavras_msg) - _SHINGLE + 1):
        janela = " ".join(palavras_msg[i:i + _SHINGLE])
        for j in range(i, i + _SHINGLE):
            if janela in do_caso:
                em_trecho[j] = True
            if janela in do_cliente:
                cobertas[j] = True
    return sum(1 for t, c in zip(em_trecho, cobertas) if t and not c) >= _TOLERANCIA


def vazamentos_na_mensagem(mensagem: str, pareceres: list[Parecer], texto_do_cliente: str = "") -> list[str]:
    """Aponta dados internos que nao podem aparecer ao usuario: ids/fontes, trechos crus, jargao.
    Palavras que o PROPRIO cliente escreveu (ex.: nome longo de produto) nao contam como trecho de outro caso."""
    problemas: list[str] = []
    m = _norm(mensagem)
    palavras_m = re.findall(r"\w+", m)
    do_cliente = _janelas(re.findall(r"\w+", _norm(texto_do_cliente)))
    for p in pareceres:
        for e in p.evidencias:
            if _norm(e.chunk_id) in m or _norm(e.fonte) in m:
                problemas.append(f"identificador interno '{e.chunk_id}'")
            if _copia_de_outro_caso(palavras_m, re.findall(r"\w+", _norm(e.texto)), do_cliente):
                problemas.append(f"trecho cru de caso anterior ({e.chunk_id})")
    if "chamados-200" in m:
        problemas.append("nome do arquivo da base")
    # ids internos de trecho/arquivo da central (o nome publico do documento, ex.: 'POL DEV 03', pode ser citado)
    if (re.search(r"\b(?:pol-[a-z]+-\d+|com-\d{4}-\d{3}|bol-\d{4}-\d{2}|rev-[a-z]+-v\d+)\b", m)
            or "politicas/" in m or "central-documentos" in m):
        problemas.append("identificador interno de regra da politica")
    for termo in _JARGAO:
        if re.search(rf"(?<!\w){re.escape(termo)}(?!\w)", m):
            problemas.append(f"jargao interno '{termo}'")
    return list(dict.fromkeys(problemas))
