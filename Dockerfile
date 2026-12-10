# syntax=docker/dockerfile:1.7
# Imagem do serviço Quantum Commerce (web + agentes). Multi-stage: o estágio final não tem pip nem ferramentas
# de build, roda como usuário sem privilégios e aceita sistema de arquivos somente leitura (graváveis: /tmp e /dados).
#
#   docker build -t quantum:local .
#   docker run --rm -p 8080:8080 --env-file .env -e AMBIENTE=local -v quantum-dados:/dados --read-only \
#     --tmpfs /tmp quantum:local                                   # serviço (python -m src quantum)
#   docker run --rm --env-file .env -v quantum-dados:/dados quantum:local seed   # base fictícia (idempotente)

# Debian 13 (trixie), fixada por digest: atualizar o digest é um PR (o Trivy no CI mostra quando vale a pena).
ARG PYTHON_IMAGE=python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS dependencias
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY requirements.lock /tmp/requirements.lock
# --require-hashes: cada pacote confere com o hash do lock (cadeia de suprimentos); só wheels, sem compilar nada.
RUN /opt/venv/bin/pip install --require-hashes --only-binary=:all: -r /tmp/requirements.lock \
 && /opt/venv/bin/pip uninstall -y pip setuptools wheel || true

FROM ${PYTHON_IMAGE} AS final
LABEL org.opencontainers.image.title="quantum-commerce" \
      org.opencontainers.image.source="https://github.com/mlpelegrini/fiap-poc-multi-agents"
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    HOST=0.0.0.0 \
    PORT=8080 \
    DB_PATH=/dados/quantum.db \
    TRACE_DIR=/tmp/traces
# Correções de segurança do Debian publicadas depois do digest fixado (o Trivy reprova HIGH/CRITICAL com correção).
# pip e setuptools do Python base saem da imagem final: nada de instalar pacote em execução.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && (python -m pip uninstall -y pip setuptools wheel >/dev/null 2>&1 || true) \
 && groupadd --system --gid 10001 quantum \
 && useradd --system --uid 10001 --gid quantum --home-dir /nonexistent --shell /usr/sbin/nologin quantum \
 && mkdir -p /dados /tmp/traces && chown quantum:quantum /dados /tmp/traces && chmod 1777 /tmp
WORKDIR /app
COPY --from=dependencias /opt/venv /opt/venv
COPY --chown=root:root src/ src/
COPY --chown=root:root data/ data/
USER 10001:10001
# No Fargate, um volume da task montado num diretório herda dono e permissões da imagem só se o diretório estiver
# declarado em VOLUME; sem isso nasce root:0755 e o usuário 10001 não grava (ex.: trace em /tmp/traces).
VOLUME ["/tmp", "/dados"]
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=120s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request as u; sys.exit(0 if u.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT','8080')}/health/live\", timeout=2).status == 200 else 1)"]
ENTRYPOINT ["python", "-m", "src"]
CMD ["quantum"]
