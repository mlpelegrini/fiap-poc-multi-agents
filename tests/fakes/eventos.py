"""Barramento de eventos em memoria so para testes (mesmo contrato do adaptador SQLite)."""
import threading

from src.ports.eventos import EventoUI


class EventosFake:
    def __init__(self):
        self._e: list[EventoUI] = []
        self._cond = threading.Condition()

    def publicar(self, atendimento_id, tipo, dados):
        with self._cond:
            ev = EventoUI(id=len(self._e) + 1, atendimento_id=atendimento_id, tipo=tipo, dados=dict(dados))
            self._e.append(ev)
            self._cond.notify_all()
            return ev

    def desde(self, ultimo_id, atendimento_id=None, tipos=None):
        with self._cond:
            return [e for e in self._e if e.id > ultimo_id and (atendimento_id is None or e.atendimento_id == atendimento_id)
                    and (tipos is None or e.tipo in tipos)]

    def aguardar(self, ultimo_id, timeout, atendimento_id=None, tipos=None):
        with self._cond:
            return self._cond.wait_for(lambda: any(
                e.id > ultimo_id and (atendimento_id is None or e.atendimento_id == atendimento_id)
                and (tipos is None or e.tipo in tipos) for e in self._e), timeout=timeout)
