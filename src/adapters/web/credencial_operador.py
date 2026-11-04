"""Credencial do operador (variaveis de ambiente, nunca no repositorio) e limite de tentativas de login.

A comparacao e em tempo constante sobre digests de tamanho fixo, e SEMPRE confere usuario e senha (nao revela qual
dos dois errou, nem pelo tempo de resposta). Nao ha credencial padrao: sem configuracao, o painel fica indisponivel."""
import hashlib
import hmac
import threading
import time

TAMANHO_MINIMO_SENHA = 8


def _digest(valor: str) -> bytes:
    return hashlib.sha256(valor.encode("utf-8")).digest()


class CredenciaisOperador:
    def __init__(self, usuario: str, senha: str):
        usuario = usuario.strip()
        if not usuario:
            raise ValueError("OPERADOR_USUARIO não pode ser vazio")
        if len(senha) < TAMANHO_MINIMO_SENHA:
            raise ValueError(f"OPERADOR_SENHA precisa ter ao menos {TAMANHO_MINIMO_SENHA} caracteres")
        self._usuario, self._d_usuario, self._d_senha = usuario, _digest(usuario), _digest(senha)

    @property
    def usuario(self) -> str:
        return self._usuario

    def conferir(self, usuario: str, senha: str) -> bool:
        ok_usuario = hmac.compare_digest(_digest(usuario.strip()), self._d_usuario)
        ok_senha = hmac.compare_digest(_digest(senha), self._d_senha)
        return ok_usuario and ok_senha

    def __repr__(self) -> str:                      # nunca expor a senha em logs/tracebacks
        return f"CredenciaisOperador(usuario={self._usuario!r}, senha=***)"


class LimitadorDeTentativas:
    """Bloqueia uma origem apos `maximo` falhas dentro de `janela_s` (em memoria; reinicia com o processo).
    Limite de uma instancia local: atras de proxy reverso a chave seria o IP do proxy."""

    def __init__(self, maximo: int = 5, janela_s: float = 600.0):
        self._max, self._janela = maximo, janela_s
        self._falhas: dict[str, list[float]] = {}
        self._trava = threading.Lock()

    def _recentes(self, chave: str, agora: float) -> list[float]:
        recentes = [t for t in self._falhas.get(chave, []) if agora - t < self._janela]
        if recentes:
            self._falhas[chave] = recentes
        else:
            self._falhas.pop(chave, None)
        return recentes

    def bloqueado(self, chave: str, agora: float | None = None) -> bool:
        with self._trava:
            return len(self._recentes(chave, agora if agora is not None else time.time())) >= self._max

    def falhou(self, chave: str, agora: float | None = None) -> None:
        agora = agora if agora is not None else time.time()
        with self._trava:
            self._recentes(chave, agora)
            self._falhas.setdefault(chave, []).append(agora)

    def limpar(self, chave: str) -> None:
        with self._trava:
            self._falhas.pop(chave, None)
