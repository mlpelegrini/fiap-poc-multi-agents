"""Configuração do multiagente por ambiente (GitOps, ADR 008): gitops/<amb>/agents.yaml.

    python -m infra.gitops hash             # versão do pacote de prompts do código atual
    python -m infra.gitops validar          # CI: os dois arquivos válidos e gitops/staging no hash do código
    python -m infra.gitops env staging      # agent gate: variáveis de ambiente da configuração (KEY=VALUE)

O Terraform (infra/ambientes) lê o mesmo arquivo, grava a configuração no SSM e a leva à task definition; ele também
recalcula o hash dos prompts e recusa o apply se não bater (precondition). Este módulo e o Terraform calculam o hash
do mesmo jeito: SHA-256 da concatenação dos SHA-256 (hex) de cada arquivo, com finais de linha LF, 16 primeiros hex.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

RAIZ = Path(__file__).resolve().parent.parent
AMBIENTES = ("staging", "prod")


class _Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Modelo(_Estrito):
    provedor: Literal["anthropic"]           # o único provedor calibrado no gate e configurado na infra
    llm: str = Field(min_length=1)
    embedding: str = Field(min_length=1)


class Prompts(_Estrito):
    versao: str = Field(pattern=r"^[0-9a-f]{16}$")
    arquivos: tuple[str, ...] = Field(min_length=1)

    @field_validator("arquivos")
    @classmethod
    def _dentro_do_repositorio(cls, arquivos: tuple[str, ...]) -> tuple[str, ...]:
        for a in arquivos:
            if Path(a).is_absolute() or ".." in Path(a).parts:
                raise ValueError(f"arquivo de prompt fora do repositório: {a!r}")
        return arquivos


class Decodificacao(_Estrito):
    temperature: float | None = Field(default=None, ge=0.0, le=1.0)
    max_tokens: int = Field(ge=256, le=16384)


class Recuperacao(_Estrito):
    k: int = Field(ge=1, le=20)
    similaridade_minima: float = Field(gt=0.0, lt=1.0)


class Flags(_Estrito):
    # Propostas (ADR 008): ainda não lidas pela aplicação. Só o valor que o sistema de hoje honra é aceito,
    # para o arquivo nunca declarar um comportamento que o ambiente não tem.
    multiagente_ativado: Literal[True]
    hitl_escalada_ativo: Literal[True]


class Agents(_Estrito):
    versao: Literal[1]
    ambiente: Literal["staging", "prod"]
    modelo: Modelo
    prompts: Prompts
    decodificacao: Decodificacao
    recuperacao: Recuperacao
    flags: Flags


class ErroGitops(Exception):
    pass


def arquivo(ambiente: str, raiz: Path = RAIZ) -> Path:
    if ambiente not in AMBIENTES:
        raise ErroGitops(f"ambiente inválido: {ambiente!r} (use {' ou '.join(AMBIENTES)})")
    return raiz / "gitops" / ambiente / "agents.yaml"


def carregar(ambiente: str, raiz: Path = RAIZ) -> Agents:
    caminho = arquivo(ambiente, raiz)
    try:
        dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        agents = Agents.model_validate(dados)
    except FileNotFoundError as e:
        raise ErroGitops(f"{caminho.relative_to(raiz)} não existe") from e
    except (yaml.YAMLError, ValidationError) as e:
        raise ErroGitops(f"{caminho.relative_to(raiz)} inválido:\n{e}") from e
    if agents.ambiente != ambiente:
        raise ErroGitops(f"{caminho.relative_to(raiz)} declara ambiente={agents.ambiente!r}")
    return agents


def versao_dos_prompts(arquivos: tuple[str, ...] | list[str], raiz: Path = RAIZ) -> str:
    partes = []
    for a in arquivos:
        caminho = raiz / a
        if not caminho.is_file():
            raise ErroGitops(f"arquivo de prompt não encontrado: {a}")
        texto = caminho.read_text(encoding="utf-8").replace("\r\n", "\n")
        partes.append(hashlib.sha256(texto.encode("utf-8")).hexdigest())
    return hashlib.sha256("".join(partes).encode("utf-8")).hexdigest()[:16]


def validar(raiz: Path = RAIZ) -> list[str]:
    """Problemas encontrados (lista vazia = ok). Staging precisa estar no hash do código; prod pode estar atrás
    (a promoção é o PR que atualiza gitops/prod), mas precisa listar os mesmos arquivos."""
    problemas: list[str] = []
    carregados: dict[str, Agents] = {}
    for amb in AMBIENTES:
        try:
            carregados[amb] = carregar(amb, raiz)
        except ErroGitops as e:
            problemas.append(str(e))
    if "staging" in carregados:
        s = carregados["staging"]
        try:
            atual = versao_dos_prompts(s.prompts.arquivos, raiz)
            if atual != s.prompts.versao:
                problemas.append(
                    f"os prompts mudaram (hash do código {atual}, gitops/staging {s.prompts.versao}): "
                    f"atualize prompts.versao em gitops/staging/agents.yaml para {atual}")
        except ErroGitops as e:
            problemas.append(str(e))
    if len(carregados) == 2 and carregados["staging"].prompts.arquivos != carregados["prod"].prompts.arquivos:
        problemas.append("gitops/staging e gitops/prod listam arquivos de prompt diferentes")
    return problemas


def variaveis(agents: Agents) -> dict[str, str]:
    """As mesmas variáveis que a task definition recebe (infra/ambientes/aplicacao.tf)."""
    env = {
        "LLM_PROVIDER": agents.modelo.provedor,
        "ANTHROPIC_LLM_MODEL": agents.modelo.llm,
        "VOYAGE_EMBEDDING_MODEL": agents.modelo.embedding,
        "LLM_MAX_TOKENS": str(agents.decodificacao.max_tokens),
        "RETRIEVAL_K": str(agents.recuperacao.k),
        "RECUPERACAO_MINIMA": str(agents.recuperacao.similaridade_minima),
        "PROMPTS_VERSAO": agents.prompts.versao,
    }
    if agents.decodificacao.temperature is not None:
        env["LLM_TEMPERATURE"] = str(agents.decodificacao.temperature)
    return env


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["hash"] and len(argv) == 1:
            print(versao_dos_prompts(carregar("staging").prompts.arquivos))
            return 0
        if argv[:1] == ["validar"] and len(argv) == 1:
            problemas = validar()
            for p in problemas:
                print(f"::error::GitOps: {p}")
            if not problemas:
                print("GitOps: gitops/staging e gitops/prod válidos; prompts de staging no hash do código")
            return 1 if problemas else 0
        if argv[:1] == ["env"] and len(argv) == 2:
            for chave, valor in variaveis(carregar(argv[1])).items():
                print(f"{chave}={valor}")
            return 0
    except ErroGitops as e:
        print(f"::error::GitOps: {e}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
