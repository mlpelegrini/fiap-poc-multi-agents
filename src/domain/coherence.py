"""Regras puras de coerencia entre status sugerido, lacunas e acoes ao cliente."""
from src.domain.models import Gap, GapType
from src.domain.status import TicketStatus

# A base so tem chamados passados rotulados: nao ha politica nem resolucao registrada.
# Lacuna permanente e NAO bloqueante: o parecer e fundamentado em padroes de casos, e isso
# precisa ser dito ao usuario; mas nao impede, por si so, um parecer RESOLVIDO.
GAP_BASE_SEM_POLITICA = Gap(
    tipo=GapType.INCOMPLETO,
    descricao=("A base de conhecimento so contem chamados anteriores; nao ha politica da empresa nem "
               "resolucao registrada. O parecer se apoia em padroes de casos semelhantes."))

# Lacuna do roteamento: o classificador teve baixa confianca. Nao bloqueia pareceres; o dominio
# impede RESOLVIDO (ver TicketState.proposed_status) e o usuario deve ser avisado.
GAP_CLASSIFICACAO_INCERTA = Gap(
    tipo=GapType.INCOMPLETO,
    descricao="Nao ficou claro a qual assunto o chamado se refere; a classificacao teve baixa confianca.")

_BLOQUEANTES = frozenset({GapType.AUSENTE, GapType.CONFLITANTE, GapType.RECUPERACAO_FRACA, GapType.ERRO})


def gaps_bloqueantes(gaps: list[Gap]) -> list[Gap]:
    return [g for g in gaps if g.tipo in _BLOQUEANTES]


def incoerencias_do_parecer(status: TicketStatus, gaps: list[Gap], acoes_cliente: list[str]) -> list[str]:
    problemas: list[str] = []
    if not status.is_final:
        problemas.append(f"status {status.value} nao e final")
    if status is TicketStatus.RESOLVIDO and (bloq := gaps_bloqueantes(gaps)):
        tipos = ", ".join(sorted({g.tipo.value for g in bloq}))
        problemas.append(f"RESOLVIDO e incoerente com lacunas bloqueantes ({tipos})")
    if status is TicketStatus.AGUARDANDO_CLIENTE and not any(a.strip() for a in acoes_cliente):
        problemas.append("AGUARDANDO_CLIENTE exige ao menos uma acao clara para o cliente")
    return problemas
