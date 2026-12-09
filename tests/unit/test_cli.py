import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from src.adapters.cli import criar_app
from src.adapters.csv_source import CsvKnowledgeSource
from src.domain.errors import ConfigurationError
from src.domain.status import TicketStatus as S
from src.ports.trace import ChunkTrace, TraceEvent
from tests.fakes.handler import FakeHandler
from tests.fakes.trace import InMemoryTrace

CSV = Path(__file__).resolve().parents[2] / "data" / "chamados-200.csv"
CHAMADOS = CsvKnowledgeSource(CSV).load()
runner = CliRunner()
ENV = {"COLUMNS": "200"}


def sistema(handler=None, trace=None):
    return SimpleNamespace(handler=handler or FakeHandler(), trace=trace or InMemoryTrace(), chamados=CHAMADOS)


def invocar(args, sis=None, **kw):
    sis = sis or sistema()
    app = criar_app(lambda: sis)
    return runner.invoke(app, args, env=ENV, **kw), sis


def test_atender_texto_livre_mostra_status_mensagem_passos_e_avisos_e_envia_o_ticket():
    r, sis = invocar(["atender", "Meu pedido nao chegou", "--produto", "Mouse", "--id", "T-9"])
    assert r.exit_code == 0, r.output
    for esperado in ("T-9", "AGUARDANDO_CLIENTE", "Mensagem de teste.", "Envie o numero do pedido.", "Aviso de teste."):
        assert esperado in r.output
    ticket, excluir = sis.handler.recebidos[0]
    assert (ticket.id, ticket.texto, ticket.produto) == ("T-9", "Meu pedido nao chegou", "Mouse")
    assert excluir == frozenset()


def test_id_automatico_quando_nao_informado():
    r, sis = invocar(["atender", "Qualquer coisa"])
    assert r.exit_code == 0 and sis.handler.recebidos[0][0].id.startswith("CLI-")


def test_chamado_da_base_usa_os_dados_do_csv_e_exclui_o_proprio_registro_do_rag():
    c = CHAMADOS[0]
    r, sis = invocar(["atender", "--chamado", c.id])
    assert r.exit_code == 0, r.output
    ticket, excluir = sis.handler.recebidos[0]
    assert (ticket.id, ticket.texto, ticket.produto) == (c.id, c.texto, c.produto)
    assert (ticket.tipo_cliente, ticket.vendedor, ticket.categoria_informada) == (
        c.tipo_cliente, c.vendedor, c.categoria_informada)
    assert excluir == frozenset({c.id})       # avaliacao nao e inflada pelo proprio registro


def test_chamado_inexistente_e_erro_de_uso_claro():
    r, _ = invocar(["atender", "--chamado", "R99999"])
    assert r.exit_code == 2 and "R99999" in r.output and "Traceback" not in r.output


def test_texto_de_arquivo_utf8(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("Recebi o produto com defeito: não liga ✓", encoding="utf-8")
    r, sis = invocar(["atender", "--arquivo", str(f)])
    assert r.exit_code == 0 and sis.handler.recebidos[0][0].texto == "Recebi o produto com defeito: não liga ✓"
    r, _ = invocar(["atender", "--arquivo", str(tmp_path / "nao-existe.txt")])
    assert r.exit_code == 2 and "nao-existe" in r.output


@pytest.mark.parametrize("args", [
    ["atender"],
    ["atender", "texto", "--chamado", "R00144"],
    ["atender", "texto", "--arquivo", "x.txt"],
    ["atender", "   "],
])
def test_exatamente_uma_fonte_de_texto_nao_vazia(args):
    r, sis = invocar(args)
    assert r.exit_code == 2 and sis.handler.recebidos == [] and "Traceback" not in r.output


@pytest.mark.parametrize("status,codigo", [(S.RESOLVIDO, 0), (S.AGUARDANDO_CLIENTE, 0), (S.IMPOSSIVEL, 0),
                                           (S.ESCALADO_HUMANO, 0), (S.ERRO, 3)])
def test_codigo_de_saida_reflete_o_status_real(status, codigo):
    r, _ = invocar(["atender", "texto"], sistema(FakeHandler(status)))
    assert r.exit_code == codigo and status.value in r.output


def test_json_imprime_so_o_resultado_estruturado():
    r, _ = invocar(["atender", "texto", "--id", "J1", "--json"])
    dados = json.loads(r.output)
    assert dados["ticket_id"] == "J1" and dados["status"] == "AGUARDANDO_CLIENTE"
    assert dados["resposta"]["desfecho"] == "INSTRUCOES"


def test_erro_de_configuracao_e_mensagem_simples_com_codigo_1_sem_traceback():
    def falha():
        raise ConfigurationError("Configuracao incompleta:\n  - LLM_MODEL nao definido")
    r = runner.invoke(criar_app(falha), ["atender", "texto"], env=ENV)
    assert r.exit_code == 1 and "LLM_MODEL" in r.output and "Traceback" not in r.output


def test_fontes_internas_nao_aparecem_na_saida_normal():
    class H(FakeHandler):
        def handle(self, ticket, excluir_ids=frozenset()):
            res = super().handle(ticket, excluir_ids)
            return res.model_copy(update={"resposta": res.resposta.model_copy(
                update={"fontes": ["chamados-200.csv:R00077 (linha 9)"]})})
    r, _ = invocar(["atender", "texto"], sistema(H()))
    assert "R00077" not in r.output and "chamados-200" not in r.output


# ---------- comando trace e --debug ----------
def trace_semeado(execucao="exec-1"):
    t = InMemoryTrace()
    base = dict(execucao=execucao, ticket_id="T1")
    t.record(TraceEvent(**base, agente="orquestrador", etapa="ticket_recebido", status="EM_ANALISE"))
    from src.ports.llm import ToolCall
    t.record(TraceEvent(**base, agente="classificador", etapa="classificacao", status="EM_ANALISE",
                        tool_calls=[ToolCall(id="c1", name="entrega",
                                             arguments={"confianca": 0.91, "justificativa": "atraso"})],
                        decisao={"areas": ["entrega"], "sem_rota": False}))
    t.record(TraceEvent(**base, agente="subagente:entrega", etapa="subagente", status="AGUARDANDO_CLIENTE",
                        chunks=[ChunkTrace(id="R00010", score=0.74, texto="texto do caso", linha_csv=11,
                                           classe="entrega", usado=True),
                                ChunkTrace(id="R00020", score=0.31, texto="outro caso", linha_csv=21,
                                           classe="entrega", usado=False)],
                        gaps=[{"tipo": "incompleto", "descricao": "base sem politica"}]))
    t.record(TraceEvent(**base, agente="orquestrador", etapa="status_final", status="AGUARDANDO_CLIENTE",
                        erros=["algo falhou"]))
    return t


def test_trace_mostra_rota_origem_tool_use_chunks_usados_lacunas_status_e_erros():
    r, _ = invocar(["trace", "T1"], sistema(trace=trace_semeado()))
    assert r.exit_code == 0, r.output
    for esperado in ("classificacao", "entrega", "0.91", "R00010", "0.74", "usado", "R00020", "0.31",
                     "incompleto", "AGUARDANDO_CLIENTE", "algo falhou", "exec-1"):
        assert esperado in r.output, esperado


def test_trace_json_devolve_os_eventos_crus():
    r, _ = invocar(["trace", "T1", "--json"], sistema(trace=trace_semeado()))
    eventos = [json.loads(l) for l in r.output.strip().splitlines()]
    assert [e["etapa"] for e in eventos] == ["ticket_recebido", "classificacao", "subagente", "status_final"]


def test_trace_de_chamado_sem_registro_e_erro_claro():
    r, _ = invocar(["trace", "NADA"])
    assert r.exit_code == 1 and "NADA" in r.output


def test_debug_apos_atender_mostra_o_trace_da_execucao():
    t = trace_semeado("exec-fake")   # execucao devolvida pelo FakeHandler
    h = FakeHandler()
    r, _ = invocar(["atender", "texto", "--id", "T1", "--debug"], sistema(h, t))
    assert r.exit_code == 0 and "R00010" in r.output and "classificador" in r.output


def test_saida_nunca_quebra_com_caracteres_que_o_console_nao_codifica():
    import io

    from src.adapters.cli import configurar_saida
    bruto = io.BytesIO()
    stream = io.TextIOWrapper(bruto, encoding="cp1252", newline="")
    configurar_saida(stream)
    stream.write("Resolvido ✓ 😀 → ok")     # sem a configuracao: UnicodeEncodeError
    stream.flush()
    assert bruto.getvalue().decode("cp1252").startswith("Resolvido ")


def test_configurar_saida_ignora_streams_sem_reconfigure():
    from src.adapters.cli import configurar_saida
    configurar_saida(object())   # nao levanta


def test_ajuda_descreve_cada_comando():
    r, _ = invocar(["--help"])
    assert "Atende um chamado" in r.output and "Mostra o trace" in r.output


# ---------- comando avaliar ----------
CASOS = Path(__file__).resolve().parents[2] / "avaliacao" / "casos.json"


def test_avaliar_so_validar_nao_carrega_o_sistema_nem_chama_o_handler():
    def nao_deve_carregar():
        raise AssertionError("sistema carregado")
    r = runner.invoke(criar_app(nao_deve_carregar), ["avaliar", "--so-validar"], env=ENV)
    assert r.exit_code == 0, r.output
    assert "37 casos" in r.output and "válido" in r.output


def test_avaliar_arquivo_invalido_e_erro_de_configuracao_claro(tmp_path):
    ruim = tmp_path / "c.json"
    ruim.write_text("{", encoding="utf-8")
    r, _ = invocar(["avaliar", "--casos", str(ruim), "--so-validar"])
    assert r.exit_code == 1 and "inválido" in r.output and "Traceback" not in r.output


def test_avaliar_roda_so_os_casos_pedidos_e_grava_resultado(tmp_path):
    sis = sistema(trace=InMemoryTrace())
    sis.handler.trace = sis.trace
    r, _ = invocar(["avaliar", "--caso", "AV-01", "--saida", str(tmp_path)], sis=sis)
    assert [t.id for t, _ in sis.handler.recebidos] == ["AV-01"]
    assert (tmp_path / "avaliacao.json").is_file() and (tmp_path / "avaliacao.md").is_file()
    dados = json.loads((tmp_path / "avaliacao.json").read_text(encoding="utf-8"))
    assert [d["caso_id"] for d in dados] == ["AV-01"]


def test_avaliar_caso_inexistente_e_erro_de_uso():
    r, _ = invocar(["avaliar", "--caso", "AV-99"])
    assert r.exit_code == 2 and "AV-99" in r.output


def test_avaliar_limite_reduz_a_quantidade_de_casos(tmp_path):
    sis = sistema()
    invocar(["avaliar", "--limite", "2", "--saida", str(tmp_path)], sis=sis)
    assert len(sis.handler.recebidos) == 2


def test_avaliar_sai_com_codigo_4_quando_algum_caso_reprova(tmp_path):
    # o FakeHandler nao grava trace -> todo caso reprova por trace incompleto
    r, _ = invocar(["avaliar", "--limite", "1", "--saida", str(tmp_path)])
    assert r.exit_code == 4 and "reprovad" in r.output


# ---------- selecao interativa do provedor ----------
def test_selecao_de_provedor_sem_terminal_interativo_nao_adivinha(monkeypatch):
    import io

    from src.adapters.cli import escolher_provedor_interativo
    monkeypatch.setattr("sys.stdin", io.StringIO(""))        # StringIO.isatty() e False
    with pytest.raises(ConfigurationError, match="LLM_PROVIDER"):
        escolher_provedor_interativo(["openai", "anthropic"])


def test_selecao_de_provedor_com_terminal_usa_a_resposta_digitada(monkeypatch):
    from src.adapters import cli
    monkeypatch.setattr("sys.stdin", type("TTY", (), {"isatty": lambda self: True})())
    monkeypatch.setattr(cli.typer, "prompt", lambda texto, type=None: "anthropic")
    assert cli.escolher_provedor_interativo(["openai", "anthropic"]) == "anthropic"


def _escolher(monkeypatch, *respostas):
    """Roda a selecao com as respostas digitadas em sequencia; devolve (escolha, texto exibido)."""
    from src.adapters import cli
    monkeypatch.setattr("sys.stdin", type("TTY", (), {"isatty": lambda self: True})())
    fila, exibido = list(respostas), []
    monkeypatch.setattr(cli.typer, "prompt", lambda texto, type=None: (exibido.append(texto), fila.pop(0))[1])
    monkeypatch.setattr(cli.typer, "echo", lambda texto="", **k: exibido.append(str(texto)))
    return cli.escolher_provedor_interativo(["openai", "anthropic"]), "\n".join(exibido)


@pytest.mark.parametrize("resposta,esperado", [("1", "openai"), ("2", "anthropic"), (" 2 ", "anthropic"),
                                               ("OpenAI", "openai"), ("ANTHROPIC", "anthropic")])
def test_selecao_de_provedor_aceita_o_numero_ou_o_nome_sem_diferenciar_maiusculas(monkeypatch, resposta, esperado):
    # caso real: digitar "OpenAI" derrubava a aplicacao (a escolha exigia o texto exato e minusculo)
    assert _escolher(monkeypatch, resposta)[0] == esperado


def test_selecao_de_provedor_lista_as_opcoes_numeradas(monkeypatch):
    _, exibido = _escolher(monkeypatch, "1")
    assert "1) OpenAI" in exibido and "2) Anthropic" in exibido and "1 ou 2" in exibido


def test_resposta_invalida_explica_e_pergunta_de_novo_sem_derrubar_a_aplicacao(monkeypatch):
    escolha, exibido = _escolher(monkeypatch, "3", "gemini", "2")
    assert escolha == "anthropic" and exibido.count("Opção inválida") == 2


def test_o_comando_servir_foi_removido():
    # a pagina local da fase 1 foi substituida pelo servico Quantum Commerce (`quantum`)
    r = runner.invoke(criar_app(lambda: sistema()), ["servir"], env=ENV)
    assert r.exit_code == 2
