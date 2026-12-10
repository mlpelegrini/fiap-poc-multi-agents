"""Raiz de composicao: unico lugar que le a configuracao, instancia adaptadores e injeta dependencias."""
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import uvicorn
from dotenv import dotenv_values
from pydantic import BaseModel, SecretStr

from src.adapters.anthropic_federacao import federacao_configurada, problemas_da_federacao
from src.adapters.central_documentos import PoliticaCentral, carregar_central
from src.adapters.csv_source import CsvKnowledgeSource
from src.adapters.embedding_openai import OpenAIEmbedding
from src.adapters.embedding_voyage import VoyageEmbedding
from src.adapters.hybrid_retriever import ChromaHybridRetriever
from src.adapters.jsonl_trace import JsonlTrace
from src.adapters.llm_anthropic import AnthropicLLM
from src.adapters.llm_openai import OpenAILLM
from src.adapters.seed_csv import ler_linhas_seed
from src.adapters.sqlite_db import banco_acessivel
from src.adapters.sqlite_eventos import SqliteEventos
from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.adapters.sqlite_trace import SqliteTrace
from src.adapters.trace_composto import TraceComEventos, TraceComposto
from src.application.acoes_operador import AcoesDoOperador
from src.application.agente_atendimento import AgenteAtendimento
from src.application.area_agent import build_area_agents
from src.application.atendimento_casos import (
    AbrirAtendimento,
    ConsultarRastreio,
    IniciarAtendimento,
    ListarAtendimentos,
    ListarPedidos,
    ObterAtendimento,
    ReabrirAtendimento,
)
from src.application.classifier import Classifier
from src.application.composer import Composer
from src.application.enviar_mensagem import EnviarMensagem
from src.application.identificacao import IdentificarCliente, ListarClientes
from src.application.operador import DetalharAtendimento, ListarFila
from src.application.process_ticket import ProcessTicket
from src.application.seed import construir_seed, gravar_seed
from src.domain.errors import ConfigurationError
from src.domain.models import Chamado
from src.domain.policy import LIMIARES, Limiares
from src.ports.embedding import EmbeddingPort
from src.ports.eventos import EventosPort
from src.ports.llm import LLMPort
from src.ports.ticket_handler import TicketHandlerPort
from src.ports.trace import TracePort

RAIZ = Path(__file__).resolve().parents[1]
_PROVIDERS = ("openai", "anthropic")


def carregar_ambiente(arquivo_env: Path | str = RAIZ / ".env",
                      ambiente: Mapping[str, str] | None = None) -> dict[str, str]:
    """Le o .env (se existir); variaveis ja definidas no ambiente prevalecem sobre o arquivo."""
    base = {k: v for k, v in dotenv_values(arquivo_env).items() if v is not None} if Path(arquivo_env).is_file() else {}
    return {**base, **dict(os.environ if ambiente is None else ambiente)}


def provedores_com_chave(env: Mapping[str, str]) -> list[str]:
    """Provedores de LLM cuja chave esta presente (ordem fixa: openai, anthropic)."""
    return [p for p, var in (("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY"))
            if (env.get(var) or "").strip() or (p == "anthropic" and federacao_configurada(env))]


# Identificadores da federacao da Anthropic (nenhum e segredo). O token OIDC do GitHub fica fora da Config.
_VARS_FEDERACAO = ("ANTHROPIC_FEDERATION_RULE_ID", "ANTHROPIC_ORGANIZATION_ID", "ANTHROPIC_SERVICE_ACCOUNT_ID",
                   "ANTHROPIC_WORKSPACE_ID", "ANTHROPIC_IDENTITY_TOKEN_FILE")


AMBIENTES_LOCAIS = frozenset({"", "local", "dev"})


def ambiente_de_nuvem(env: Mapping[str, str]) -> bool:
    """AMBIENTE=staging/prod (ou qualquer valor fora de local/dev): sem terminal e sem adivinhacao."""
    return (env.get("AMBIENTE") or "").strip().lower() not in AMBIENTES_LOCAIS


def resolver_provedor(env: Mapping[str, str], perguntar: Callable[[list[str]], str]) -> dict[str, str]:
    """Com as DUAS chaves e sem LLM_PROVIDER explicito, o usuario escolhe; nos demais casos nada muda.
    Em ambiente de nuvem (AMBIENTE=staging/prod) LLM_PROVIDER e obrigatorio: falha rapido, nunca abre menu."""
    env = dict(env)
    if (env.get("LLM_PROVIDER") or "").strip():
        return env
    if ambiente_de_nuvem(env):
        raise ConfigurationError(
            f"AMBIENTE={env['AMBIENTE'].strip()} exige LLM_PROVIDER explícito (openai ou anthropic): em container "
            "não há escolha interativa nem provedor deduzido pelas chaves presentes.")
    opcoes = provedores_com_chave(env)
    if len(opcoes) < 2:
        return env
    escolha = perguntar(opcoes)
    if escolha not in opcoes:
        raise ConfigurationError(f"provedor inválido ({escolha!r}); use um de: {', '.join(opcoes)}")
    return {**env, "LLM_PROVIDER": escolha}


# provedor do LLM -> (var do modelo do LLM, var do modelo de embeddings). A Anthropic nao tem API de
# embeddings: com ela, os embeddings vem da Voyage AI.
_MODELOS = {"openai": ("OPENAI_LLM_MODEL", "OPENAI_EMBEDDING_MODEL"),
            "anthropic": ("ANTHROPIC_LLM_MODEL", "VOYAGE_EMBEDDING_MODEL")}
_EMBEDDING_DO = {"openai": "openai", "anthropic": "voyage"}


class Config(BaseModel):
    llm_provider: Literal["openai", "anthropic"]
    llm_model: str
    embedding_model: str
    openai_api_key: SecretStr | None = None      # SecretStr: nunca aparece em repr/log/dump
    anthropic_api_key: SecretStr | None = None
    # Workload Identity Federation (sem chave): quando configurada, prevalece sobre ANTHROPIC_API_KEY
    anthropic_federacao: dict[str, str] | None = None
    voyage_api_key: SecretStr | None = None
    openai_reasoning_effort: str | None = None
    data_path: Path = RAIZ / "data" / "chamados-200.csv"
    central_path: Path = RAIZ / "data" / "central-documentos"      # base de KM&PE (intacta)
    curadoria_path: Path = RAIZ / "data" / "curadoria-central.json"
    # Calibrado para os embeddings reais (ver src/domain/policy.py); recalibre se trocar o embedding.
    recuperacao_minima: float = LIMIARES.recuperacao_minima
    trace_dir: Path = RAIZ / "traces"
    k: int = 5
    # Decodificação (GitOps, ADR 008): max_tokens = o padrão de sempre; temperature None = padrão do provedor.
    llm_max_tokens: int = 4096
    llm_temperature: float | None = None

    @property
    def embedding_provider(self) -> str:
        return _EMBEDDING_DO[self.llm_provider]

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Config":
        """Valida tudo de uma vez e lista o que falta. Nunca inclui valores de chaves nas mensagens."""
        def get(nome: str) -> str:
            return (env.get(nome) or "").strip()

        problemas: list[str] = []
        provider: str | None = get("LLM_PROVIDER")
        if not provider:
            com_chave = provedores_com_chave(env)
            if len(com_chave) == 2:
                provider = None
                problemas.append("há chaves da OpenAI e da Anthropic: escolha o provedor "
                                 "(LLM_PROVIDER=openai ou LLM_PROVIDER=anthropic)")
            else:
                provider = com_chave[0] if com_chave else "openai"
        elif provider not in _PROVIDERS:
            problemas.append(f"LLM_PROVIDER inválido ({provider!r}); use um de: {', '.join(_PROVIDERS)}")
            provider = None
        llm_model = emb_model = ""
        if provider:
            var_llm, var_emb = _MODELOS[provider]
            llm_model, emb_model = get(var_llm) or get("LLM_MODEL"), get(var_emb) or get("EMBEDDING_MODEL")
            if not llm_model:
                problemas.append(f"{var_llm} (ou LLM_MODEL): modelo do LLM não definido")
            if not emb_model:
                problemas.append(f"{var_emb} (ou EMBEDDING_MODEL): modelo de embeddings não definido")
            if provider == "anthropic":
                if federacao_configurada(env):
                    problemas += problemas_da_federacao(env)
                elif not get("ANTHROPIC_API_KEY"):
                    problemas.append("ANTHROPIC_API_KEY não definida (necessária com LLM_PROVIDER=anthropic, "
                                     "salvo com a federação ANTHROPIC_FEDERATION_RULE_ID/ANTHROPIC_ORGANIZATION_ID)")
                if not get("VOYAGE_API_KEY"):
                    problemas.append("VOYAGE_API_KEY não definida (a Anthropic não tem API de embeddings; "
                                     "os embeddings do RAG usam a Voyage AI)")
            elif not get("OPENAI_API_KEY"):
                problemas.append("OPENAI_API_KEY não definida (necessária para o LLM e os embeddings "
                                 "com LLM_PROVIDER=openai)")
        k = 5
        if get("RETRIEVAL_K"):
            try:
                k = int(get("RETRIEVAL_K"))
                if k < 1:
                    raise ValueError
            except ValueError:
                problemas.append(f"RETRIEVAL_K inválido ({get('RETRIEVAL_K')!r}); use um inteiro >= 1")
        recuperacao = LIMIARES.recuperacao_minima
        if get("RECUPERACAO_MINIMA"):
            try:
                recuperacao = float(get("RECUPERACAO_MINIMA"))
                if not 0 < recuperacao < 1:
                    raise ValueError
            except ValueError:
                problemas.append(f"RECUPERACAO_MINIMA inválido ({get('RECUPERACAO_MINIMA')!r}); use um número entre 0 e 1")
        max_tokens = 4096
        if get("LLM_MAX_TOKENS"):
            try:
                max_tokens = int(get("LLM_MAX_TOKENS"))
                if max_tokens < 256:
                    raise ValueError
            except ValueError:
                problemas.append(f"LLM_MAX_TOKENS inválido ({get('LLM_MAX_TOKENS')!r}); use um inteiro >= 256")
        temperature = None
        if get("LLM_TEMPERATURE"):
            try:
                temperature = float(get("LLM_TEMPERATURE"))
                if not 0 <= temperature <= 1:
                    raise ValueError
            except ValueError:
                problemas.append(f"LLM_TEMPERATURE inválido ({get('LLM_TEMPERATURE')!r}); use um número entre 0 e 1")
        if problemas:
            raise ConfigurationError(
                "Configuração incompleta ou inválida:\n  - " + "\n  - ".join(problemas)
                + "\nCopie .env.example para .env e preencha, ou exporte as variáveis no ambiente.")
        extras = {}
        if get("DATA_PATH"):
            extras["data_path"] = Path(get("DATA_PATH"))
        if get("TRACE_DIR"):
            extras["trace_dir"] = Path(get("TRACE_DIR"))
        return cls(llm_provider=provider, llm_model=llm_model, embedding_model=emb_model, k=k,
                   recuperacao_minima=recuperacao, llm_max_tokens=max_tokens, llm_temperature=temperature,
                   openai_api_key=get("OPENAI_API_KEY") or None,
                   anthropic_api_key=get("ANTHROPIC_API_KEY") or None,
                   anthropic_federacao=({v: get(v) for v in _VARS_FEDERACAO if get(v)}
                                        if provider == "anthropic" and federacao_configurada(env) else None),
                   voyage_api_key=get("VOYAGE_API_KEY") or None,
                   openai_reasoning_effort=get("OPENAI_REASONING_EFFORT") or None, **extras)


@dataclass
class Sistema:
    handler: TicketHandlerPort
    trace: TracePort
    chamados: list[Chamado]
    politicas: PoliticaCentral | None = None


def montar(config: Config, llm: LLMPort, embedding: EmbeddingPort, trace: TracePort | None = None) -> Sistema:
    """Ligacao pura das pecas (sem rede): base CSV -> retriever hibrido -> agentes -> caso de uso."""
    chamados = CsvKnowledgeSource(config.data_path).load()
    retriever = ChromaHybridRetriever(embedding)
    retriever.index(chamados)
    trace = trace or JsonlTrace(config.trace_dir)
    politicas = PoliticaCentral(*carregar_central(config.central_path, config.curadoria_path), embedding)
    handler = ProcessTicket(Classifier(llm), build_area_agents(llm, retriever, k=config.k, politicas=politicas, limiares=Limiares(
        recuperacao_minima=config.recuperacao_minima, confianca_minima=LIMIARES.confianca_minima)),
                            Composer(llm), trace, retriever=retriever, k=config.k)
    return Sistema(handler=handler, trace=trace, chamados=chamados, politicas=politicas)


@dataclass
class Servico:
    """Casos de uso da fase 2 ja ligados aos adaptadores (o que a web usa)."""
    abrir: AbrirAtendimento
    enviar: EnviarMensagem
    listar_pedidos: ListarPedidos
    rastreio: ConsultarRastreio
    listar_atendimentos: ListarAtendimentos
    obter: ObterAtendimento
    reabrir: ReabrirAtendimento
    iniciar: IniciarAtendimento
    identificar: IdentificarCliente
    listar_clientes: ListarClientes
    fila: ListarFila
    acoes: AcoesDoOperador
    detalhar: DetalharAtendimento
    repos: object
    trace: TracePort
    eventos: EventosPort
    sistema: Sistema
    versoes: dict[str, str] = field(default_factory=dict)   # o que esta ativo (vai em cada resposta da API)


@dataclass
class Persistencia:
    """Repositorios, eventos e trace de um mesmo banco, mais a sonda de prontidao e um nome para mensagens."""
    repos: object
    eventos: EventosPort
    trace: TracePort
    pronto: Callable[[], bool]
    nome: str


def persistencia_sqlite(caminho: Path | str) -> Persistencia:
    repos = criar_repositorios_sqlite(caminho)                 # tambem aplica as migracoes (schema versionado)
    return Persistencia(repos, SqliteEventos(caminho), SqliteTrace(caminho), lambda: banco_acessivel(caminho),
                        f"SQLite {caminho}")


def persistencia_postgres(banco) -> Persistencia:
    from src.adapters.postgres_eventos import PostgresEventos
    from src.adapters.postgres_repositorios import criar_repositorios_postgres
    from src.adapters.postgres_trace import PostgresTrace
    repos = criar_repositorios_postgres(banco)                 # migra (advisory lock: varias tasks podem subir juntas)
    return Persistencia(repos, PostgresEventos(banco), PostgresTrace(banco), banco.acessivel, "PostgreSQL")


def _banco_postgres(env: Mapping[str, str]):
    """DATABASE_URL=postgresql://... escolhe o Postgres; sem ela, SQLite em DB_PATH. A senha pode vir de PGPASSWORD."""
    from src.adapters.postgres_db import PostgresBanco, e_url_postgres
    url = (env.get("DATABASE_URL") or "").strip()
    if not url:
        return None
    if not e_url_postgres(url):
        raise ConfigurationError("DATABASE_URL precisa começar com postgresql:// (para SQLite, use DB_PATH).")
    return PostgresBanco(url)


def _caminho_sqlite(env: Mapping[str, str]) -> Path:
    return Path(env.get("DB_PATH") or RAIZ / "data" / "quantum.db")


def montar_servico(config: Config, llm: LLMPort, embedding: EmbeddingPort, db: "Path | Persistencia") -> Servico:
    """Fase 2: repositorios + Agente de Atendimento sobre o fluxo da fase 1 (injetado por porta).
    `db` e a persistencia ja aberta, ou o caminho de um SQLite (atalho usado pelos testes e pela execucao local)."""
    p = db if isinstance(db, Persistencia) else persistencia_sqlite(db)
    repos, eventos = p.repos, p.eventos
    # trace: banco (fonte do operador) + JSONL (auditoria em arquivo, como na fase 1) + aviso em tempo real
    trace = TraceComEventos(TraceComposto(p.trace, JsonlTrace(config.trace_dir)), eventos)
    sistema = montar(config, llm, embedding, trace)
    agente = AgenteAtendimento(llm, sistema.handler, repos.pedidos, trace)
    return Servico(
        abrir=AbrirAtendimento(repos.clientes, repos.pedidos, repos.atendimentos, trace),
        enviar=EnviarMensagem(repos.clientes, repos.pedidos, repos.atendimentos, agente, trace, eventos),
        listar_pedidos=ListarPedidos(repos.pedidos), rastreio=ConsultarRastreio(repos.pedidos),
        listar_atendimentos=ListarAtendimentos(repos.atendimentos, repos.pedidos),
        obter=ObterAtendimento(repos.atendimentos), reabrir=ReabrirAtendimento(repos.atendimentos, trace),
        iniciar=IniciarAtendimento(repos.clientes, repos.pedidos, repos.atendimentos, trace),
        identificar=IdentificarCliente(repos.clientes), listar_clientes=ListarClientes(repos.clientes),
        fila=ListarFila(repos.atendimentos, repos.clientes, repos.pedidos, trace),
        acoes=AcoesDoOperador(repos.clientes, repos.pedidos, repos.atendimentos, agente, trace, eventos),
        detalhar=DetalharAtendimento(repos.atendimentos, repos.clientes, repos.pedidos, trace),
        repos=repos, trace=trace, eventos=eventos, sistema=sistema, versoes=versoes_ativas(config))


def versoes_ativas(config: Config) -> dict[str, str]:
    """Provedor e modelos em uso. Os hashes de prompt e corpus entram com o GitOps (etapa 5)."""
    return {"provedor": config.llm_provider, "modelo": config.llm_model, "embeddings": config.embedding_model}


MIN_API_TOKEN = 32


def token_da_api(env: Mapping[str, str]) -> str | None:
    """API_ATENDER_TOKEN (Secrets Manager na nuvem). Ausente: a API fica indisponivel. Nunca ecoa o valor."""
    token = (env.get("API_ATENDER_TOKEN") or "").strip()
    if not token:
        return None
    if len(token) < MIN_API_TOKEN:
        raise ConfigurationError(f"API_ATENDER_TOKEN precisa de pelo menos {MIN_API_TOKEN} caracteres "
                                 "(gere com: python -c \"import secrets; print(secrets.token_urlsafe(32))\").")
    return token


def criar_llm(config: Config) -> LLMPort:
    if config.llm_provider == "anthropic":
        if config.anthropic_federacao:
            from src.adapters.anthropic_federacao import credenciais_federadas
            origem = {k: v for k, v in os.environ.items() if k.startswith("ACTIONS_ID_TOKEN_REQUEST_")}
            return AnthropicLLM(model=config.llm_model, max_tokens=config.llm_max_tokens,
                                temperature=config.llm_temperature,
                                credenciais=credenciais_federadas({**origem, **config.anthropic_federacao}))
        return AnthropicLLM(model=config.llm_model, max_tokens=config.llm_max_tokens,
                            temperature=config.llm_temperature, api_key=_segredo(config.anthropic_api_key))
    return OpenAILLM(model=config.llm_model, api_key=_segredo(config.openai_api_key),
                     reasoning_effort=config.openai_reasoning_effort)


def criar_embedding(config: Config) -> EmbeddingPort:
    if config.embedding_provider == "voyage":
        return VoyageEmbedding(model=config.embedding_model, api_key=_segredo(config.voyage_api_key))
    return OpenAIEmbedding(model=config.embedding_model, api_key=_segredo(config.openai_api_key))


def criar_sistema(config: Config) -> Sistema:
    """Instancia os adaptadores reais (LLM e embeddings do provedor configurado) e monta o sistema."""
    return montar(config, criar_llm(config), criar_embedding(config))


def _segredo(valor: SecretStr | None) -> str | None:
    return valor.get_secret_value() if valor else None


@dataclass(frozen=True)
class ParametrosServidor:
    host: str
    porta: int
    forwarded_allow_ips: str


def parametros_servidor(env: Mapping[str, str], porta_padrao: int) -> ParametrosServidor:
    """Bind e porta do servidor. Sem variaveis, continua so local (127.0.0.1), como nas fases 1 e 2. No container:
    HOST=0.0.0.0, PORT e FORWARDED_ALLOW_IPS (faixa da VPC) para confiar nos X-Forwarded-* do load balancer."""
    bruto = (env.get("PORT") or "").strip()
    try:
        porta = int(bruto) if bruto else porta_padrao
    except ValueError:
        porta = 0
    if not 1 <= porta <= 65535:
        raise ConfigurationError(f"PORT inválida ({bruto!r}): use um número entre 1 e 65535.")
    return ParametrosServidor(host=(env.get("HOST") or "").strip() or "127.0.0.1", porta=porta,
                              forwarded_allow_ips=(env.get("FORWARDED_ALLOW_IPS") or "").strip() or "127.0.0.1")


class ServidorComEncerramento(uvicorn.Server):
    """O uvicorn chama handle_exit no SIGINT (Ctrl+C) e no SIGTERM (parada da task no ECS): os fluxos SSE abertos
    terminam sozinhos, senao o servidor esperaria por eles ate o stopTimeout."""
    def handle_exit(self, sig, frame):
        from src.adapters.sse import ENCERRANDO
        ENCERRANDO.set()
        super().handle_exit(sig, frame)


def rodar_uvicorn(app, params: ParametrosServidor) -> None:
    """Como uvicorn.run, mas o Ctrl+C/SIGTERM tambem encerra os fluxos SSE abertos (senao o servidor espera por
    eles e o encerramento termina em CancelledError/KeyboardInterrupt)."""
    try:
        ServidorComEncerramento(uvicorn.Config(
            app, host=params.host, port=params.porta, log_level="warning", timeout_graceful_shutdown=5,
            proxy_headers=True, forwarded_allow_ips=params.forwarded_allow_ips)).run()
    except KeyboardInterrupt:        # o uvicorn re-emite o Ctrl+C ao terminar; uvicorn.run tambem o ignora
        pass


def credenciais_do_operador(env: Mapping[str, str]):
    """Credencial do painel do operador, SO do ambiente. Nenhuma definida -> None (painel indisponivel, nunca ha
    credencial padrao). Uma so, ou senha fraca -> erro claro (sem ecoar valores)."""
    from src.adapters.web.credencial_operador import CredenciaisOperador
    usuario, senha = (env.get("OPERADOR_USUARIO") or "").strip(), env.get("OPERADOR_SENHA") or ""
    if not usuario and not senha:
        return None
    if not usuario or not senha:
        raise ConfigurationError("Defina OPERADOR_USUARIO e OPERADOR_SENHA juntas (uma delas está ausente). Veja .env.example.")
    try:
        return CredenciaisOperador(usuario, senha)
    except ValueError as e:
        raise ConfigurationError(f"Credencial do operador inválida: {e}.") from e


def montar_quantum(env: Mapping[str, str], llm: LLMPort, embedding: EmbeddingPort, config: Config):
    """Monta o servico web Quantum Commerce (sem rede: LLM e embeddings chegam injetados)."""
    import secrets

    from src.adapters.web.quantum import criar_app_quantum
    from src.adapters.web.seguranca import HOSTS_LOCAIS
    banco = _banco_postgres(env)
    if banco is not None:
        persistencia = persistencia_postgres(banco)
    else:
        db = _caminho_sqlite(env)
        if not db.is_file():
            raise ConfigurationError(f"banco {db} não encontrado; gere a base fictícia com: python -m src seed")
        persistencia = persistencia_sqlite(db)
    segredo = (env.get("SESSAO_SEGREDO") or "").strip()
    if not segredo:
        segredo = secrets.token_urlsafe(32)          # aleatorio por processo: as sessoes caem ao reiniciar
        print("Aviso: SESSAO_SEGREDO não definido; usando segredo temporário (as sessões expiram ao reiniciar).")
    operador = credenciais_do_operador(env)
    api_token = token_da_api(env)                  # valida antes da indexacao (cara): falha rapido
    if operador is None:
        print("Aviso: OPERADOR_USUARIO/OPERADOR_SENHA não definidos; o painel /operador ficará indisponível.")
    extra = frozenset(h.strip().lower() for h in (env.get("HOSTS_PERMITIDOS") or "").split(",") if h.strip())
    return criar_app_quantum(montar_servico(config, llm, embedding, persistencia), segredo,
                             hosts_permitidos=HOSTS_LOCAIS | extra,
                             cookie_seguro=(env.get("COOKIE_SEGURO") or "").strip().lower() in {"1", "true", "sim"},
                             operador=operador, prontidao=persistencia.pronto, api_token=api_token)


def servir_quantum(porta: int) -> None:
    """Sobe o servico. No container, HOST/PORT/FORWARDED_ALLOW_IPS vem do ambiente (PORT prevalece sobre --porta)."""
    import sys

    from src.adapters.cli import escolher_provedor_interativo
    env = resolver_provedor(carregar_ambiente(os.environ.get("ENV_FILE") or RAIZ / ".env"), escolher_provedor_interativo)
    params = parametros_servidor(env, porta_padrao=porta)
    config = Config.from_env(env)
    print("Preparando a base de conhecimento (indexação)...", file=sys.stderr)
    app = montar_quantum(env, criar_llm(config), criar_embedding(config), config)
    print(f"Quantum Commerce em http://localhost:{params.porta}/help  (Ctrl+C para encerrar)")
    rodar_uvicorn(app, params)


def semear(db: Path | None = None, recriar: bool = False, csv: Path | None = None,
           env: Mapping[str, str] | None = None) -> str:
    """Migra o schema e grava a seed ficticia. Idempotente: rodar de novo (ex.: a task de cada deploy) regrava os
    mesmos clientes, pedidos e rastreio e preserva os atendimentos. `recriar` apaga tudo antes, e e recusado em prod.
    `--db` (SQLite) prevalece sobre DATABASE_URL."""
    env = carregar_ambiente(os.environ.get("ENV_FILE") or RAIZ / ".env") if env is None else env
    origem = Path(csv or env.get("DATA_PATH") or RAIZ / "data" / "chamados-200.csv")
    if recriar and (env.get("AMBIENTE") or "").strip().lower() == "prod":
        raise ConfigurationError("--recriar apaga os atendimentos e é recusado com AMBIENTE=prod.")
    dados = construir_seed(ler_linhas_seed(origem))          # le e valida o CSV antes de tocar no banco
    banco = None if db is not None else _banco_postgres(env)
    if banco is not None:
        try:
            if recriar:
                banco.apagar_tudo()
            r, onde = persistencia_postgres(banco).repos, "PostgreSQL"
            gravar_seed(dados, r.clientes, r.pedidos)
        finally:
            banco.fechar()
    else:
        caminho = Path(db) if db is not None else _caminho_sqlite(env)
        if recriar:
            for sufixo in ("", "-wal", "-shm"):
                Path(str(caminho) + sufixo).unlink(missing_ok=True)
        r, onde = criar_repositorios_sqlite(caminho), str(caminho)
        gravar_seed(dados, r.clientes, r.pedidos)
    return f"Seed aplicada em {onde}: {len(dados.clientes)} clientes, {len(dados.pedidos)} pedidos."


def main() -> None:
    """Ponto de entrada de `python -m src`: monta a CLI; o sistema so e criado quando um comando precisa."""
    import sys

    from src.adapters.cli import configurar_saida, criar_app, escolher_provedor_interativo

    configurar_saida(sys.stdout)
    configurar_saida(sys.stderr)

    def carregar() -> Sistema:
        env = carregar_ambiente(os.environ.get("ENV_FILE") or RAIZ / ".env")
        return criar_sistema(Config.from_env(resolver_provedor(env, escolher_provedor_interativo)))

    criar_app(carregar, semear=semear, quantum=servir_quantum)(prog_name="python -m src")
