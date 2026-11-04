class KnowledgeBaseError(Exception):
    """Base de conhecimento ausente ou invalida."""


class ConfigurationError(Exception):
    """Configuracao ausente (ex.: chave de API)."""


class RetrievalError(Exception):
    """Falha de recuperacao (ex.: indice nao construido)."""


class ClassificationError(Exception):
    """O classificador devolveu algo inutilizavel (tool inexistente, argumentos invalidos...).

    `tool_calls` guarda o tool_use original do modelo, para a auditoria mostrar o que causou a falha.
    """

    def __init__(self, message: str, tool_calls: list | tuple = ()):
        super().__init__(message)
        self.tool_calls = list(tool_calls)


class LLMError(Exception):
    """Falha ao chamar ou interpretar a resposta do provedor de LLM."""


class ComposerError(Exception):
    """O compositor devolveu uma resposta inutilizavel ou falhou.

    `tool_calls` guarda a saida rejeitada do modelo (quando houve), para a auditoria ver o que foi recusado.
    """

    def __init__(self, message: str, tool_calls: list | tuple = ()):
        super().__init__(message)
        self.tool_calls = list(tool_calls)


class TraceError(Exception):
    """Falha ao gravar ou ler o trace de auditoria."""


class ConflitoDeVersao(Exception):
    """Escrita concorrente: o atendimento mudou desde que foi lido (controle otimista de versao)."""


class AtendimentoInexistente(Exception):
    """O atendimento referenciado nao existe."""


class PedidoNaoEncontrado(Exception):
    """Pedido inexistente OU de outro cliente: a mensagem e a mesma nos dois casos (nao revela a existencia)."""


class AtendimentoNaoEncontrado(Exception):
    """Atendimento inexistente OU de outro cliente (indistinguiveis de proposito)."""


class ClienteNaoEncontrado(Exception):
    """Cliente inexistente."""


class AtendimentoOcupado(Exception):
    """Ja ha um turno em processamento neste atendimento (ou ele foi alterado por outro ator): tente de novo."""


class AcaoNaoPermitida(Exception):
    """A acao do operador nao e valida no estado atual (ou falta justificativa/dado): nada foi gravado."""


class SemPropostaPendente(AcaoNaoPermitida):
    """Nao ha proposta retida aguardando decisao neste atendimento."""
