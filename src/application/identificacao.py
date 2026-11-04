"""Identificacao do cliente (login simples por selecao de cliente ficticio; sem senha real)."""
from src.domain.atendimento import Cliente
from src.domain.errors import ClienteNaoEncontrado
from src.ports.repositorios import ClienteRepository


class ListarClientes:
    def __init__(self, clientes: ClienteRepository):
        self._clientes = clientes

    def executar(self) -> list[Cliente]:
        return self._clientes.listar()


class IdentificarCliente:
    def __init__(self, clientes: ClienteRepository):
        self._clientes = clientes

    def executar(self, cliente_id: str) -> Cliente:
        c = self._clientes.obter(cliente_id)
        if c is None:
            raise ClienteNaoEncontrado(f"cliente {cliente_id} não encontrado")
        return c
