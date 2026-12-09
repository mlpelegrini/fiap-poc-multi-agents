"""Interface de linha de comando (adaptador de entrada). Nao conhece o dominio de decisao: so usa
a porta TicketHandlerPort e le o trace pela TracePort. O sistema e injetado (ver bootstrap)."""
import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import typer
from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.text import Text

from src.adapters.avaliacao import amostrar, carregar_casos, carregar_docs_por_area, executar, resumo
from src.adapters.csv_source import CsvKnowledgeSource
from src.domain.errors import ConfigurationError, KnowledgeBaseError, TraceError
from src.domain.models import Ticket
from src.domain.status import TicketStatus
from src.ports.ticket_handler import TicketResult
from src.ports.trace import TraceEvent

_ERRO_USO = 2
_ERRO_CONFIG = 1
_ERRO_ATENDIMENTO = 3
_REPROVADOS = 4
_RAIZ = Path(__file__).resolve().parents[2]


def _console() -> Console:
    return Console(highlight=False)


def _falhar(msg: str, codigo: int) -> NoReturn:
    typer.echo(msg, err=True)
    raise typer.Exit(codigo)


def _render_resultado(r: TicketResult) -> Panel:
    linhas = [Text(r.resposta.mensagem)]
    if r.resposta.proximos_passos:
        linhas.append(Text("\nPróximos passos:", style="bold"))
        linhas += [Text(f"  - {p}") for p in r.resposta.proximos_passos if p.strip()]
    if r.resposta.avisos:
        linhas.append(Text("\nO que você precisa saber:", style="bold"))
        linhas += [Text(f"  - {a}") for a in r.resposta.avisos]
    linhas.append(Text(f"\nExecução {r.execucao} · detalhes: python -m src trace {r.ticket_id}", style="dim"))
    corpo = Text("\n").join(linhas)
    return Panel(corpo, title=f"Chamado {r.ticket_id} · Status: {r.status.value}", title_align="left")


def _linhas_do_evento(e: TraceEvent) -> list[Text]:
    cab = f"[{e.etapa}] {e.agente}" + (f"  status={e.status}" if e.status else "") + f"  {e.ts}"
    out = [Text(cab, style="bold")]
    for tc in e.tool_calls:
        out.append(Text(f"  tool_use: {tc.name} {json.dumps(tc.arguments, ensure_ascii=False)}"))
    for chave, valor in e.decisao.items():
        out.append(Text(f"  decisao.{chave}: {json.dumps(valor, ensure_ascii=False)}"))
    if e.entrada_projetada:
        out.append(Text(f"  entrada: {json.dumps(e.entrada_projetada, ensure_ascii=False)[:200]}", style="dim"))
    for c in e.chunks:
        marca = "usado" if c.usado else "recuperado"
        out.append(Text(f"  chunk {c.id} (linha {c.linha_csv}, classe {c.classe}) score={c.score:.2f} {marca}: "
                        f"{c.texto[:100]}"))
    for g in e.gaps:
        out.append(Text(f"  lacuna {g['tipo']}: {g['descricao']}"))
    for erro in e.erros:
        out.append(Text(f"  ERRO: {erro}", style="red"))
    return out


def _render_trace(console: Console, eventos: list[TraceEvent]) -> None:
    console.print(Text(f"Trace do chamado {eventos[0].ticket_id} - execucao {eventos[0].execucao}", style="bold"))
    for e in eventos:
        for linha in _linhas_do_evento(e):
            console.print(linha)


def _eventos_da_ultima_execucao(eventos: list[TraceEvent]) -> list[TraceEvent]:
    ultima = eventos[-1].execucao
    return [e for e in eventos if e.execucao == ultima]


def criar_app(carregar_sistema: Callable[[], Any],
              semear: Callable[[Path | None, bool], str] | None = None,
              quantum: Callable[[int], None] | None = None) -> typer.Typer:
    """`carregar_sistema()` devolve objeto com .handler, .trace e .chamados (ou levanta ConfigurationError)."""
    app = typer.Typer(add_completion=False, no_args_is_help=True,
                      help="Atendimento de chamados de e-commerce com multiagentes e RAG.")

    def _sistema() -> Any:
        try:
            return carregar_sistema()
        except ConfigurationError as e:
            _falhar(str(e), _ERRO_CONFIG)

    @app.command("atender", help="Atende um chamado: classifica, consulta a base e responde ao cliente.")
    def atender(
        texto: str | None = typer.Argument(None, help="Texto do chamado."),
        arquivo: Path | None = typer.Option(None, "--arquivo", "-f", help="Arquivo UTF-8 com o texto."),
        chamado: str | None = typer.Option(None, "--chamado", "-c",
                                           help="Id de um chamado da base (ex.: R00144); o proprio registro "
                                                "e excluido da recuperacao."),
        produto: str | None = typer.Option(None, "--produto", help="Nome do produto."),
        id_: str | None = typer.Option(None, "--id", help="Id do chamado (padrao: gerado)."),
        como_json: bool = typer.Option(False, "--json", help="Saida estruturada em JSON."),
        debug: bool = typer.Option(False, "--debug", help="Mostra tambem o trace da execucao."),
    ) -> None:
        if sum(x is not None for x in (texto, arquivo, chamado)) != 1:
            _falhar("Informe exatamente uma fonte: TEXTO, --arquivo ou --chamado.", _ERRO_USO)
        if arquivo is not None:
            try:
                texto = arquivo.read_text(encoding="utf-8")
            except OSError as e:
                _falhar(f"Não foi possível ler o arquivo {arquivo}: {e}", _ERRO_USO)
        sis = _sistema()
        excluir: frozenset[str] = frozenset()
        campos: dict[str, Any] = {"produto": produto}
        if chamado is not None:
            c = next((x for x in sis.chamados if x.id == chamado), None)
            if c is None:
                _falhar(f"Chamado {chamado!r} não existe na base.", _ERRO_USO)
            texto, excluir = c.texto, frozenset({c.id})
            campos = c.campos_do_ticket()
            id_ = id_ or c.id
        try:
            ticket = Ticket(id=id_ or f"CLI-{uuid.uuid4().hex[:8]}", texto=texto or "", **campos)
        except ValidationError:
            _falhar("O texto do chamado está vazio.", _ERRO_USO)

        resultado: TicketResult = sis.handler.handle(ticket, excluir)
        console = _console()
        if como_json:
            typer.echo(resultado.model_dump_json(indent=2))
        else:
            console.print(_render_resultado(resultado))
        if debug:
            try:
                eventos = [e for e in sis.trace.read(ticket.id) if e.execucao == resultado.execucao]
            except TraceError as e:
                _falhar(str(e), _ERRO_ATENDIMENTO)
            if eventos:
                _render_trace(console, eventos)
        if resultado.status is TicketStatus.ERRO:
            raise typer.Exit(_ERRO_ATENDIMENTO)

    @app.command("trace", help="Mostra o trace auditável de um chamado (rota, trechos usados, lacunas, status).")
    def trace(
        ticket_id: str = typer.Argument(..., help="Id do chamado."),
        todas: bool = typer.Option(False, "--todas", help="Todas as execucoes (padrao: a ultima)."),
        como_json: bool = typer.Option(False, "--json", help="Eventos crus, um JSON por linha."),
    ) -> None:
        sis = _sistema()
        try:
            eventos = sis.trace.read(ticket_id)
        except TraceError as e:
            _falhar(str(e), _ERRO_ATENDIMENTO)
        if not eventos:
            _falhar(f"Nenhum trace encontrado para o chamado {ticket_id!r}.", _ERRO_CONFIG)
        if not todas:
            eventos = _eventos_da_ultima_execucao(eventos)
        if como_json:
            for e in eventos:
                typer.echo(e.model_dump_json())
        else:
            _render_trace(_console(), eventos)

    @app.command("avaliar", help="Roda o conjunto de avaliação (casos reais + adversariais) e confere critérios "
                                 "estruturais do resultado e do trace.")
    def avaliar(
        casos_path: Path = typer.Option(_RAIZ / "avaliacao" / "casos.json", "--casos", help="Arquivo de casos."),
        caso: list[str] = typer.Option([], "--caso", help="Roda só estes ids (repetível)."),
        limite: int | None = typer.Option(None, "--limite", min=1, help="Roda só os N primeiros casos."),
        saida: Path = typer.Option(_RAIZ / "avaliacao" / "resultados", "--saida", help="Pasta dos resultados."),
        so_validar: bool = typer.Option(False, "--so-validar", help="Só valida o arquivo de casos (sem LLM)."),
        amostra: int | None = typer.Option(None, "--amostra-por-categoria", min=1,
                                           help="Agent gate: N casos reais por categoria (sorteio fixo) + todos os "
                                                "adversariais."),
        semente: int = typer.Option(42, "--semente", help="Semente do sorteio da amostra."),
        paralelo: int = typer.Option(1, "--paralelo", min=1, max=16, help="Casos rodando ao mesmo tempo."),
        curadoria: Path = typer.Option(_RAIZ / "data" / "curadoria-central.json", "--curadoria",
                                       help="Curadoria da central (documentos de cada área, camada de recuperação)."),
        nao_reprovar: bool = typer.Option(False, "--nao-reprovar",
                                          help="Sai com 0 mesmo com reprovados (quem decide é o agent gate)."),
    ) -> None:
        try:
            if so_validar:
                chamados = CsvKnowledgeSource(_RAIZ / "data" / "chamados-200.csv").load()
            else:
                sis = _sistema()
                chamados = sis.chamados
            casos = carregar_casos(casos_path, chamados)
        except (ConfigurationError, KnowledgeBaseError) as e:
            _falhar(str(e), _ERRO_CONFIG)
        if so_validar:
            typer.echo(f"{len(casos)} casos no arquivo, todos válidos contra a base.")
            return
        if caso:
            faltando = [c for c in caso if c not in {x.id for x in casos}]
            if faltando:
                _falhar(f"Caso(s) inexistente(s): {', '.join(faltando)}", _ERRO_USO)
            casos = [c for c in casos if c.id in set(caso)]
        if amostra is not None:
            casos = amostrar(casos, amostra, semente)
        if limite is not None:
            casos = casos[:limite]
        try:
            docs = carregar_docs_por_area(curadoria)
        except (OSError, KeyError, ValueError) as e:
            _falhar(f"Curadoria inválida ({curadoria}): {e}", _ERRO_CONFIG)
        console = _console()
        avs = executar(casos, chamados, sis.handler, sis.trace, paralelo=paralelo, docs_por_area=docs,
                       ao_terminar=lambda a: console.print(
                           f"{a.caso_id:<8} {a.status or 'sem resultado':<20} "
                           f"{'OK' if not a.falhas else 'REPROVADO'}", highlight=False))
        saida.mkdir(parents=True, exist_ok=True)
        (saida / "avaliacao.json").write_text(
            json.dumps([a.model_dump(mode="json") for a in avs], ensure_ascii=False, indent=2), encoding="utf-8")
        md = resumo(avs)
        (saida / "avaliacao.md").write_text(md, encoding="utf-8")
        reprovados = sum(1 for a in avs if a.falhas)
        typer.echo(f"{len(avs)} casos, {reprovados} reprovados. Resultado em {saida}")
        if reprovados and not nao_reprovar:
            raise typer.Exit(_REPROVADOS)

    if quantum is not None:
        @app.command("quantum", help="Sobe o serviço Quantum Commerce (/help e /operador). Gere a base antes com `seed`.")
        def servir_quantum(porta: int = typer.Option(8000, "--porta", "-p", min=1, max=65535, help="Porta local.")) -> None:
            try:
                quantum(porta)
            except ConfigurationError as e:
                _falhar(str(e), _ERRO_CONFIG)

    if semear is not None:
        @app.command("seed", help="Migra o banco e grava a base fictícia de clientes e pedidos a partir do CSV, sem "
                                  "alterá-lo. Idempotente: rodar de novo preserva os atendimentos. Usa DATABASE_URL "
                                  "(PostgreSQL) se definida; senão SQLite.")
        def seed(db: Path | None = typer.Option(None, "--db", help="Arquivo SQLite (padrão: DB_PATH ou data/quantum.db); "
                                                                   "prevalece sobre DATABASE_URL."),
                 recriar: bool = typer.Option(False, "--recriar", help="Apaga tudo (inclusive atendimentos) antes de "
                                                                      "gravar. Recusado com AMBIENTE=prod.")) -> None:
            try:
                typer.echo(semear(db, recriar))
            except (ConfigurationError, KnowledgeBaseError) as e:
                _falhar(str(e), _ERRO_CONFIG)

    return app


def configurar_saida(stream: Any) -> None:
    """Consoles Windows (cp1252) nao codificam todo caractere que o LLM pode gerar (emoji, setas):
    substitui em vez de derrubar a CLI no meio da resposta."""
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="replace")


_DESCRICAO_PROVEDOR = {"openai": "OpenAI (modelo de linguagem e embeddings da OpenAI)",
                       "anthropic": "Anthropic (modelo Claude + embeddings da Voyage AI)"}


def escolher_provedor_interativo(opcoes: list[str]) -> str:
    """Pergunta ao usuario qual provedor usar quando ha chaves de mais de um. Sem terminal interativo (ou se a
    pergunta for cancelada) nao adivinha: exige a escolha explicita por LLM_PROVIDER."""
    import sys

    import click
    sem_escolha = ConfigurationError(
        f"Há chaves para mais de um provedor ({', '.join(opcoes)}) e a escolha não foi feita: "
        "defina LLM_PROVIDER no ambiente ou no .env, ou rode em um terminal interativo.")
    if not sys.stdin.isatty():
        raise sem_escolha
    numeros = ", ".join(str(i) for i in range(1, len(opcoes))) + f" ou {len(opcoes)}"
    typer.echo("Há chaves de mais de um provedor configuradas. Escolha qual usar:")
    for i, p in enumerate(opcoes, start=1):
        typer.echo(f"  {i}) {_DESCRICAO_PROVEDOR.get(p, p)}")
    while True:   # aceita o numero ou o nome (sem diferenciar maiusculas); resposta invalida pergunta de novo
        try:
            resposta = str(typer.prompt(f"Digite {numeros}", type=str)).strip().lower()
        except (typer.Abort, click.Abort):       # Ctrl+C, EOF ou stdin que so parece terminal (NUL no Windows)
            raise sem_escolha from None
        if resposta.isdigit() and 1 <= int(resposta) <= len(opcoes):
            return opcoes[int(resposta) - 1]
        if resposta in opcoes:
            return resposta
        typer.echo(f"Opção inválida: digite {numeros}.")
