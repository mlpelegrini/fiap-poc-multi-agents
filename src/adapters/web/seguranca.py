"""Defesas HTTP do servico web (middleware ASGI puro, para nao interferir no streaming SSE):
- Host permitido (contra DNS rebinding);
- Origin/Referer iguais ao Host em metodos que alteram estado (CSRF, alem do cookie SameSite=Strict);
- cabecalhos de seguranca em toda resposta (CSP restritiva, sem sniffing, sem frames, sem referrer externo)."""
from urllib.parse import urlparse

from starlette.responses import JSONResponse

HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "[::1]", "::1"})
METODOS_QUE_ALTERAM = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Sondas do load balancer: chegam com Host = IP da task. So GET/HEAD e sem dados, entao ficam fora da lista de hosts.
SONDAS = frozenset({"/health/live", "/health/ready"})
PREFIXO_API = "/api/"
CDN_HTMX = "https://unpkg.com"
CDN_MERMAID = "https://cdn.jsdelivr.net"        # so o painel do operador; o cliente nunca carrega o Mermaid


def host_sem_porta(valor: str) -> str:
    valor = valor.strip().lower()
    if valor.startswith("[") and "]" in valor:
        return valor[:valor.index("]") + 1]
    return valor.rsplit(":", 1)[0] if valor.count(":") == 1 else valor


def csp(extra_script: tuple[str, ...] = ()) -> str:
    scripts = " ".join(("'self'", CDN_HTMX, *extra_script))
    return ("default-src 'self'; script-src " + scripts + "; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


def csp_operador() -> str:
    """CSP do painel do operador: alem do HTMX, o Mermaid (CDN fixado + SRI). O Mermaid injeta <style> e atributos
    style no SVG que gera, entao este painel (e SO ele) aceita estilos inline; scripts continuam sem 'unsafe-inline'
    e sem 'unsafe-eval'."""
    return csp((CDN_MERMAID,)).replace("style-src 'self';", "style-src 'self' 'unsafe-inline';")


class SegurancaMiddleware:
    def __init__(self, app, hosts_permitidos: frozenset[str] = HOSTS_LOCAIS, politica_csp: str | None = None,
                 politica_operador: str | None = None):
        self.app = app
        self._hosts = frozenset(h.lower() for h in hosts_permitidos)
        self._csp = politica_csp or csp()
        self._csp_operador = politica_operador or csp_operador()

    @staticmethod
    def _cabecalho(scope, nome: bytes) -> str:
        for k, v in scope["headers"]:
            if k == nome:
                return v.decode("latin-1")
        return ""

    def _recusa(self, scope) -> str | None:
        if scope["path"] in SONDAS and scope["method"] in {"GET", "HEAD"}:
            return None
        host = self._cabecalho(scope, b"host")
        if host_sem_porta(host) not in self._hosts:
            return "host não permitido"
        # /api/* autentica por token Bearer, nunca por cookie: sem CSRF possivel, entao sem checagem de origem
        if scope["method"] in METODOS_QUE_ALTERAM and not scope["path"].startswith(PREFIXO_API):
            origem = self._cabecalho(scope, b"origin") or self._cabecalho(scope, b"referer")
            if not origem or urlparse(origem).netloc.lower() != host.lower():
                return "origem da requisição não permitida"
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        motivo = self._recusa(scope)
        if motivo:
            await JSONResponse({"detail": motivo}, status_code=403)(scope, receive, send)
            return

        politica = self._csp_operador if scope["path"] == "/operador" or scope["path"].startswith("/operador/") else self._csp

        async def enviar(msg):
            if msg["type"] == "http.response.start":
                h = list(msg.get("headers", []))
                h += [(b"content-security-policy", politica.encode()), (b"x-content-type-options", b"nosniff"),
                      (b"x-frame-options", b"DENY"), (b"referrer-policy", b"same-origin")]
                msg = {**msg, "headers": h}
            await send(msg)
        await self.app(scope, receive, enviar)
