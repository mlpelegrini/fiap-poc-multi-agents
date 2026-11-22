"""Composicao da fase 2: SQLite real + Agente de Atendimento real + fluxo da fase 1 real; so LLM/embedding sao dubles."""
from src.adapters.sqlite_repositorios import criar_repositorios_sqlite
from src.bootstrap import Config, montar_servico, semear
from src.domain.atendimento import Autor, StatusAtendimento as SA
from src.ports.llm import LLMResponse
from tests.fakes.embedding import HashEmbedding
from tests.fakes.llm import ScriptedLLM, tool_call
from tests.unit.test_seed_gravacao import CSV


def cfg(tmp_path):
    # RECUPERACAO_MINIMA: o HashEmbedding (sintetico) tem outra escala de cosseno; 0,55 e calibrado para os reais
    return Config.from_env({"LLM_MODEL": "m", "EMBEDDING_MODEL": "e", "OPENAI_API_KEY": "k",
                            "TRACE_DIR": str(tmp_path / "traces"), "RECUPERACAO_MINIMA": "0.35"})


def roteiro():
    def r(*calls):
        return LLMResponse(tool_calls=list(calls))
    return ScriptedLLM(
        r(tool_call("abrir_analise_do_caso", resumo_do_problema="produto com defeito")),
        r(tool_call("defeito", confianca=0.9, justificativa="j")),
        r(tool_call("emitir_parecer", conclusao="Faltam dados.", status_sugerido="AGUARDANDO_CLIENTE", fontes_citadas=[],
                    acoes_cliente=["Envie uma foto do defeito"], dados_faltantes=[])),
        r(tool_call("responder_cliente", mensagem="Precisamos de uma foto.", proximos_passos=["Envie uma foto do defeito"],
                    avisos=["a", "b", "c", "d", "e", "f"])),
        r(tool_call("entregar_resposta", abertura="Entendi.", fecho="Aguardo a foto.")))


def test_cliente_abre_atendimento_e_o_fluxo_completo_responde_pelo_servico(tmp_path):
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    repos = criar_repositorios_sqlite(db)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)
    llm = roteiro()
    s = montar_servico(cfg(tmp_path), llm, HashEmbedding(), db)
    a = s.abrir.executar(cliente.id, pedido.id)
    res = s.enviar.executar(cliente.id, a.id, "O produto chegou com defeito e nao funciona.", atalho="Produto com defeito")
    assert res.atendimento.status is SA.RESPONDIDO and not res.pausado
    ms = s.obter.executar(cliente.id, a.id)[1]
    assert [m.autor for m in ms] == [Autor.CLIENTE, Autor.ATENDIMENTO]
    assert ms[1].texto == "Entendi.\n\nPrecisamos de uma foto.\n\nAguardo a foto."
    etapas = [(e.agente, e.etapa) for e in s.trace.read(a.id)]
    for esperado in [("atendimento", "atendimento_decisao"), ("classificador", "classificacao"),
                     ("subagente:defeito", "subagente"), ("compositor", "composicao"), ("atendimento", "entrega_resposta")]:
        assert esperado in etapas
    # o chamado de origem do pedido (seed) nao foi usado como evidencia
    chunks = [c.id for e in s.trace.read(a.id) if e.etapa == "subagente" for c in e.chunks]
    assert pedido.origem_chamado_id not in chunks and len(chunks) > 0
    assert len(llm.calls) == 5


def test_servico_grava_trace_no_sqlite_e_no_jsonl_e_publica_eventos_em_tempo_real(tmp_path):
    from src.adapters.sqlite_trace import SqliteTrace
    db = tmp_path / "q.db"
    semear(db, csv=CSV)
    repos = criar_repositorios_sqlite(db)
    cliente = repos.clientes.listar()[0]
    pedido = next(p for p in repos.pedidos.listar(cliente.id) if p.origem_chamado_id)
    s = montar_servico(cfg(tmp_path), roteiro(), HashEmbedding(), db)
    a = s.abrir.executar(cliente.id, pedido.id)
    s.enviar.executar(cliente.id, a.id, "O produto chegou com defeito e nao funciona.")
    no_sqlite = SqliteTrace(db).read(a.id)
    assert [e.etapa for e in no_sqlite] == [e.etapa for e in s.trace.read(a.id)] and len(no_sqlite) >= 8
    assert (tmp_path / "traces" / f"{a.id}.jsonl").is_file()                     # JSONL mantido para auditoria em arquivo
    tipos = [e.tipo for e in s.eventos.desde(0, atendimento_id=a.id)]
    assert {"trace", "mensagem", "status", "digitando"} <= set(tipos)
    visiveis = s.eventos.desde(0, atendimento_id=a.id, tipos={"mensagem", "status", "digitando"})
    assert all(set(e.dados) <= {"status", "digitando", "autor", "mensagem_id"} for e in visiveis)
