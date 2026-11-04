"""Sessao assinada (HMAC-SHA256, so stdlib): o cookie guarda apenas o id do cliente e a validade. Nao e criptografado
(nao ha segredo nele); e inviolavel: qualquer alteracao, outra chave ou prazo vencido invalida a sessao."""
import base64
import hashlib
import hmac
import json
import time

TAMANHO_MINIMO_SEGREDO = 16


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Assinador:
    def __init__(self, segredo: str, finalidade: str):
        if len(segredo) < TAMANHO_MINIMO_SEGREDO:
            raise ValueError(f"o segredo de sessão precisa ter ao menos {TAMANHO_MINIMO_SEGREDO} caracteres")
        # a finalidade separa as chaves: um cookie do cliente nunca vale como cookie de operador
        self._chave = hmac.new(segredo.encode(), f"qc:{finalidade}".encode(), hashlib.sha256).digest()

    def _mac(self, corpo: str) -> str:
        return _b64(hmac.new(self._chave, corpo.encode(), hashlib.sha256).digest())

    def assinar(self, sujeito: str, validade_s: int, agora: float | None = None) -> str:
        corpo = _b64(json.dumps({"s": sujeito, "e": int((agora if agora is not None else time.time()) + validade_s)},
                                separators=(",", ":")).encode())
        return f"{corpo}.{self._mac(corpo)}"

    def verificar(self, valor: str | None, agora: float | None = None) -> str | None:
        if not valor or valor.count(".") != 1:
            return None
        corpo, mac = valor.split(".")
        if not hmac.compare_digest(mac, self._mac(corpo)):
            return None
        try:
            dados = json.loads(_unb64(corpo))
            if int(dados["e"]) < (agora if agora is not None else time.time()):
                return None
            sujeito = dados["s"]
        except (ValueError, KeyError, TypeError):
            return None
        return sujeito if isinstance(sujeito, str) and sujeito else None
