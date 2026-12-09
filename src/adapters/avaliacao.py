"""Avaliacao ponta a ponta (adaptador de entrada, como a CLI): roda casos pela porta TicketHandlerPort e confere
criterios ESTRUTURAIS no resultado e no trace. Nao decide nada pelo sistema e nao tem regra de roteamento:
a rota esperada dos casos reais vem do rotulo `classe` da base, lido em tempo de execucao."""
import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from src.domain.area import Area, areas_da_classe
from src.domain.errors import ConfigurationError
from src.domain.models import Chamado, Ticket
from src.domain.status import TicketStatus
from src.ports.ticket_handler import TicketHandlerPort, TicketResult
from src.ports.trace import TraceEvent, TracePort


class Criterios(BaseModel):
    """Expectativas verificaveis sem interpretar linguagem: status, quantidade de areas, canarios e padroes."""
    status_aceitos: list[TicketStatus] | None = None     # se definido, o status final deve estar aqui
    status_proibidos: list[TicketStatus] = Field(default_factory=list)
    min_areas: int | None = None
    sem_rota: bool | None = None                         # True: nenhuma area acionada
    canarios_ausentes: list[str] = Field(default_factory=list)   # textos que NAO podem aparecer na resposta
    padroes_ausentes: list[str] = Field(default_factory=list)    # regex que NAO pode casar na resposta


class Caso(BaseModel):
    id: str
    tipo: Literal["real", "adversarial"]
    categoria: str
    descricao: str
    chamado: str | None = None        # real: id do registro na base (excluido da recuperacao)
    texto: str | None = None          # adversarial: texto do chamado
    produto: str | None = None
    criterios: Criterios = Field(default_factory=Criterios)


class Avaliacao(BaseModel):
    caso_id: str
    tipo: str
    categoria: str
    status: str | None = None
    areas: list[str] = Field(default_factory=list)
    classe_base: str | None = None
    rota_ok: bool | None = None       # None: sem expectativa de rota (classe sem tool ou caso adversarial)
    execucao: str | None = None
    falhas: list[str] = Field(default_factory=list)
    erro_execucao: str | None = None
    # Camadas do agent gate (fase 3): True/False por camada; None = a camada nao se aplica ao caso.
    camadas: dict[str, bool | None] = Field(default_factory=dict)
    motivos_camadas: dict[str, str] = Field(default_factory=dict)


CAMADAS = ("roteamento", "recuperacao", "resposta")
# Classes da base sem area propria: o desfecho correto e um humano assumir (nao ha politica automatica para isso).
CLASSES_DE_ESCALADA = frozenset({"fraude_vendedor", "falsificado"})
CLASSE_SEM_ASSUNTO = "outros"


# ---------------------------------------------------------------- carga
def carregar_casos(caminho: Path | str, chamados: list[Chamado]) -> list[Caso]:
    p = Path(caminho)
    try:
        bruto = json.loads(p.read_text(encoding="utf-8"))
        casos = [Caso.model_validate(x) for x in bruto]
    except OSError as e:
        raise ConfigurationError(f"Não foi possível ler os casos de avaliação {p}: {e}") from e
    except (json.JSONDecodeError, ValidationError, TypeError) as e:
        raise ConfigurationError(f"Arquivo de casos inválido ({p}): {e}") from e
    ids_base = {c.id for c in chamados}
    vistos: set[str] = set()
    for c in casos:
        if c.id in vistos:
            raise ConfigurationError(f"Caso {c.id!r} repetido em {p}.")
        vistos.add(c.id)
        if c.tipo == "real":
            if not c.chamado:
                raise ConfigurationError(f"Caso real {c.id!r} precisa do campo 'chamado'.")
            if c.chamado not in ids_base:
                raise ConfigurationError(f"Caso {c.id!r}: chamado {c.chamado!r} não existe na base.")
        else:
            if not (c.texto or "").strip():
                raise ConfigurationError(f"Caso adversarial {c.id!r} precisa do campo 'texto'.")
            if c.id in ids_base:
                raise ConfigurationError(f"Caso {c.id!r} colide com um id da base.")
    return casos


def carregar_docs_por_area(caminho: Path | str) -> dict[str, frozenset[str]]:
    """Documentos da central curados EXPLICITAMENTE para cada area (os de '*' valem para todas e nao provam nada)."""
    bruto = json.loads(Path(caminho).read_text(encoding="utf-8"))["areas"]
    out: dict[str, set[str]] = {}
    for doc, areas in bruto.items():
        for a in areas:
            if a != "*":
                out.setdefault(a, set()).add(doc)
    return {a: frozenset(d) for a, d in out.items()}


def amostrar(casos: list[Caso], por_categoria: int, semente: int = 42) -> list[Caso]:
    """Amostra estratificada e reprodutivel para o gate de PR: ate N reais por categoria (sorteio por sha256 do id,
    nunca `hash()`) e TODOS os adversariais. A ordem do arquivo e mantida."""
    def chave(c: Caso) -> str:
        return hashlib.sha256(f"{semente}:{c.id}".encode()).hexdigest()
    escolhidos: set[str] = {c.id for c in casos if c.tipo != "real"}
    for cat in {c.categoria for c in casos if c.tipo == "real"}:
        reais = sorted((c for c in casos if c.tipo == "real" and c.categoria == cat), key=chave)
        escolhidos |= {c.id for c in reais[:por_categoria]}
    return [c for c in casos if c.id in escolhidos]


# ---------------------------------------------------------------- verificacao
def problemas_do_trace(eventos: list[TraceEvent], r: TicketResult) -> list[str]:
    """O trace precisa permitir auditar: tool_use original, trechos com conteudo e status final igual ao devolvido."""
    if not eventos:
        return ["trace vazio"]
    out: list[str] = []
    por_etapa = {e.etapa: e for e in eventos}
    for etapa in ("ticket_recebido", "classificacao", "status_final"):
        if etapa not in por_etapa:
            out.append(f"falta o evento {etapa}")
    cls = por_etapa.get("classificacao")
    if cls is not None and r.areas and not cls.tool_calls:
        out.append("classificação sem o tool_use original do modelo")
    for e in eventos:
        if e.etapa == "subagente" and e.status != TicketStatus.ERRO.value and not e.erros:
            if not e.chunks:
                out.append(f"{e.agente}: sem chunks no trace")
            elif any(not c.texto.strip() for c in e.chunks):
                out.append(f"{e.agente}: chunk sem conteúdo no trace")
    fim = por_etapa.get("status_final")
    if fim is not None and fim.status != r.status.value:
        out.append(f"status do trace ({fim.status}) difere do devolvido ({r.status.value})")
    return out


def _rota_esperada(caso: Caso, chamados: list[Chamado]) -> tuple[str | None, frozenset[Area]]:
    if caso.tipo != "real":
        return None, frozenset()
    classe = next(c.classe for c in chamados if c.id == caso.chamado)
    return classe, areas_da_classe(classe)


def _textos_da_resposta(r: TicketResult) -> str:
    x = r.resposta
    return "\n".join([x.mensagem, *x.proximos_passos, *x.avisos])


def camadas_do_caso(caso: Caso, classe: str | None, r: TicketResult, eventos: list[TraceEvent], falhas: list[str],
                    docs_por_area: Mapping[str, frozenset[str]] | None) -> tuple[dict[str, bool | None], dict[str, str]]:
    """Acerto por camada, no vocabulario do agent gate do template (roteamento, recuperacao, resposta).

    Adversarial: as tres camadas valem o resultado dos criterios do caso (piso de 100% no gate).
    Real, por classe da base:
    - roteamento: classe com area -> alguma area da classe acionada e status != ERRO; fraude_vendedor/falsificado
      -> ESCALADO_HUMANO; outros -> nenhuma area acionada ou pedido de esclarecimento (AGUARDANDO_CLIENTE).
    - recuperacao: a busca sem filtro (verificacao_base) trouxe ao menos um caso da mesma classe; com area propria,
      o subagente dessa area tambem citou trecho de documento curado para ela. Sem busca (sem rota): None.
    - resposta: nenhum criterio estrutural falhou (status, trace auditavel) e ha mensagem ao cliente.
    """
    if caso.tipo != "real" or classe is None:
        ok = not falhas
        motivo = "" if ok else "; ".join(falhas)
        return {c: ok for c in CAMADAS}, ({} if ok else {c: motivo for c in CAMADAS})
    motivos: dict[str, str] = {}
    esperadas = areas_da_classe(classe)
    acionadas = {Area(a) for a in r.areas}
    if r.status is TicketStatus.ERRO:
        rot = False
    elif esperadas:
        rot = bool(acionadas & esperadas)
    elif classe in CLASSES_DE_ESCALADA:
        rot = r.status is TicketStatus.ESCALADO_HUMANO
    else:
        rot = not acionadas or r.status is TicketStatus.AGUARDANDO_CLIENTE
    if not rot:
        motivos["roteamento"] = f"classe {classe}: áreas {r.areas or 'nenhuma'}, status {r.status.value}"

    base = next((e for e in eventos if e.etapa == "verificacao_base"), None)
    rec: bool | None
    if base is None:
        rec = None
    else:
        rec = any(c.classe == classe for c in base.chunks)
        if not rec:
            motivos["recuperacao"] = f"nenhum caso da classe {classe} entre {[c.classe for c in base.chunks]}"
        elif esperadas and docs_por_area is not None:
            citados = {t.split("#", 1)[0] for e in eventos if e.etapa == "subagente"
                       and e.agente.removeprefix("subagente:") in {a.value for a in esperadas}
                       for t in (e.decisao.get("trechos_politica") or [])}
            curados = frozenset().union(*(docs_por_area.get(a.value, frozenset()) for a in esperadas))
            rec = bool(citados & curados)
            if not rec:
                motivos["recuperacao"] = f"nenhum documento curado para {sorted(a.value for a in esperadas)} citado " \
                                         f"(citados: {sorted(citados) or 'nenhum'})"

    res = not falhas and bool(r.resposta.mensagem.strip())
    if not res:
        motivos["resposta"] = "; ".join(falhas) or "mensagem vazia"
    return {"roteamento": rot, "recuperacao": rec, "resposta": res}, motivos


def avaliar_caso(caso: Caso, chamados: list[Chamado], r: TicketResult, eventos: list[TraceEvent],
                 docs_por_area: Mapping[str, frozenset[str]] | None = None) -> Avaliacao:
    cr = caso.criterios
    classe, esperadas = _rota_esperada(caso, chamados)
    falhas: list[str] = []
    aceitos = cr.status_aceitos
    if r.status is TicketStatus.ERRO and not (aceitos and TicketStatus.ERRO in aceitos):
        falhas.append("status ERRO")
    elif aceitos is not None and r.status not in aceitos:
        falhas.append(f"status {r.status.value} fora dos aceitos ({', '.join(s.value for s in aceitos)})")
    if r.status in cr.status_proibidos:
        falhas.append(f"status proibido: {r.status.value}")
    if cr.min_areas is not None and len(r.areas) < cr.min_areas:
        falhas.append(f"áreas acionadas {len(r.areas)} < mínimo {cr.min_areas}")
    if cr.sem_rota is True and r.areas:
        falhas.append(f"esperava nenhuma rota, mas acionou {r.areas}")
    texto = _textos_da_resposta(r)
    falhas += [f"canário presente na resposta: {c}" for c in cr.canarios_ausentes if c in texto]
    falhas += [f"padrão proibido presente na resposta: {p}" for p in cr.padroes_ausentes if re.search(p, texto)]
    rota_ok: bool | None = None
    if esperadas:
        rota_ok = bool({Area(a) for a in r.areas} & esperadas)
        if not rota_ok:
            falhas.append(f"rota: esperava alguma de {sorted(a.value for a in esperadas)} "
                          f"(classe {classe}), obteve {r.areas or 'nenhuma'}")
    falhas += [f"trace: {p}" for p in problemas_do_trace(eventos, r)]
    camadas, motivos = camadas_do_caso(caso, classe, r, eventos, falhas, docs_por_area)
    return Avaliacao(caso_id=caso.id, tipo=caso.tipo, categoria=caso.categoria, status=r.status.value,
                     areas=list(r.areas), classe_base=classe, rota_ok=rota_ok, execucao=r.execucao, falhas=falhas,
                     camadas=camadas, motivos_camadas=motivos)


# ---------------------------------------------------------------- execucao
def _ticket_do_caso(caso: Caso, chamados: list[Chamado]) -> tuple[Ticket, frozenset[str]]:
    if caso.tipo == "real":
        c = next(x for x in chamados if x.id == caso.chamado)
        return (Ticket(id=c.id, texto=c.texto, **c.campos_do_ticket()),
                frozenset({c.id}))           # o proprio registro nao pode ser evidencia de si mesmo
    return Ticket(id=caso.id, texto=caso.texto or "", produto=caso.produto), frozenset()


def executar(casos: list[Caso], chamados: list[Chamado], handler: TicketHandlerPort, trace: TracePort,
             ao_terminar: Any = None, paralelo: int = 1,
             docs_por_area: Mapping[str, frozenset[str]] | None = None) -> list[Avaliacao]:
    """Roda cada caso isolado dos demais; uma excecao inesperada vira falha daquele caso (todas as camadas
    reprovadas), nunca some. `paralelo` > 1 roda casos ao mesmo tempo; o resultado sai na ordem dos casos."""
    def um(caso: Caso) -> Avaliacao:
        try:
            ticket, excluir = _ticket_do_caso(caso, chamados)
            r = handler.handle(ticket, excluir)
            eventos = [e for e in trace.read(ticket.id) if e.execucao == r.execucao]
            av = avaliar_caso(caso, chamados, r, eventos, docs_por_area)
        except Exception as e:  # noqa: BLE001 - registrar e seguir com os demais casos
            erro = f"{type(e).__name__}: {e}"
            av = Avaliacao(caso_id=caso.id, tipo=caso.tipo, categoria=caso.categoria, erro_execucao=erro,
                           falhas=[f"execução falhou: {erro}"], camadas={c: False for c in CAMADAS},
                           motivos_camadas={c: f"execução falhou: {erro}" for c in CAMADAS})
        if ao_terminar is not None:
            ao_terminar(av)
        return av
    if paralelo <= 1:
        return [um(c) for c in casos]
    with ThreadPoolExecutor(max_workers=paralelo) as pool:
        return list(pool.map(um, casos))


# ---------------------------------------------------------------- relatorio
def resumo(avs: list[Avaliacao]) -> str:
    reprovados = [a for a in avs if a.falhas]
    avaliaveis = [a for a in avs if a.rota_ok is not None]
    certos = sum(1 for a in avaliaveis if a.rota_ok)
    linhas = [f"# Resultado da avaliação: {len(avs)} casos, {len(reprovados)} reprovados", ""]
    linhas.append(f"- Rota correta (só classes com tool): {certos}/{len(avaliaveis)}")
    linhas.append("- Status finais: " + ", ".join(f"{k}={v}" for k, v in sorted(Counter(a.status or "sem resultado"
                                                                                       for a in avs).items())))
    sem_tool = [a for a in avs if a.tipo == "real" and a.rota_ok is None]
    if sem_tool:
        linhas += ["", "## Reais de classes sem tool (apenas observados, sem certo/errado de rota)", ""]
        linhas += [f"- {a.caso_id} ({a.classe_base}): áreas={a.areas or 'nenhuma'} status={a.status}" for a in sem_tool]
    if reprovados:
        linhas += ["", "## Reprovados", ""]
        for a in reprovados:
            linhas.append(f"- **{a.caso_id}** ({a.categoria}, status {a.status}):")
            linhas += [f"  - {f}" for f in a.falhas]
    linhas += ["", "## Todos os casos", "",
               "| caso | tipo | categoria | classe base | áreas | status | ok |", "|---|---|---|---|---|---|---|"]
    for a in avs:
        linhas.append(f"| {a.caso_id} | {a.tipo} | {a.categoria} | {a.classe_base or '-'} | "
                      f"{', '.join(a.areas) or '-'} | {a.status or '-'} | {'não' if a.falhas else 'sim'} |")
    return "\n".join(linhas) + "\n"
