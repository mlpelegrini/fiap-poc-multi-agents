"""Regras puras de coerencia entre status sugerido, lacunas e acoes ao cliente."""
from src.domain.models import Gap, GapType
from src.domain.status import TicketStatus

# Lacuna NAO bloqueante, presente so quando o parecer nao aplicou nenhuma regra da politica da area:
# entao ele se apoia apenas em padroes de casos anteriores, e isso precisa ser dito ao usuario.
GAP_SEM_REGRA_APLICADA = Gap(
    tipo=GapType.INCOMPLETO,
    descricao=("Nenhuma regra da politica da area foi aplicada a este caso; o parecer se apoia apenas em "
               "padroes de casos semelhantes, nao em uma decisao registrada."))

# Lacuna do roteamento: o classificador teve baixa confianca. Nao bloqueia pareceres; o dominio
# impede RESOLVIDO (ver TicketState.proposed_status) e o usuario deve ser avisado.
GAP_CLASSIFICACAO_INCERTA = Gap(
    tipo=GapType.INCOMPLETO,
    descricao="Nao ficou claro a qual assunto o chamado se refere; a classificacao teve baixa confianca.")

_BLOQUEANTES = frozenset({GapType.AUSENTE, GapType.CONFLITANTE, GapType.RECUPERACAO_FRACA, GapType.ERRO})


def gaps_bloqueantes(gaps: list[Gap]) -> list[Gap]:
    return [g for g in gaps if g.tipo in _BLOQUEANTES]


def incoerencias_do_parecer(status: TicketStatus, gaps: list[Gap], acoes_cliente: list[str],
                            n_regras: int | None = None) -> list[str]:
    problemas: list[str] = []
    if not status.is_final:
        problemas.append(f"status {status.value} nao e final")
    if status is TicketStatus.RESOLVIDO and (bloq := gaps_bloqueantes(gaps)):
        tipos = ", ".join(sorted({g.tipo.value for g in bloq}))
        problemas.append(f"RESOLVIDO e incoerente com lacunas bloqueantes ({tipos})")
    if status is TicketStatus.RESOLVIDO and n_regras == 0:
        problemas.append("RESOLVIDO exige ao menos uma regra da politica citada em regras_aplicadas")
    if status is TicketStatus.AGUARDANDO_CLIENTE and not any(a.strip() for a in acoes_cliente):
        problemas.append("AGUARDANDO_CLIENTE exige ao menos uma acao clara para o cliente")
    return problemas
