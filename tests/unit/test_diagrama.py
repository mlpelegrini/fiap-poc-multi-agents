"""Diagrama de sequencia (Mermaid) gerado SO a partir de eventos reais do trace: nada e fixo nem inventado."""
import re

from src.application.diagrama import diagrama_de_sequencia
from src.ports.llm import ToolCall
from src.ports.trace import ChunkTrace, TraceEvent

AID = "QC-20260101-ABC123"


def ev(agente, etapa, execucao="t1", **kw):
    return TraceEvent(execucao=execucao, ticket_id=AID, agente=agente, etapa=etapa, **kw)


def chunk(i, usado):
    return ChunkTrace(id=f"R{i:05d}", score=0.5, texto="t", linha_csv=i, classe="entrega", usado=usado)


def turno_com_analise():
    return [
        ev("orquestrador", "atendimento_aberto", execucao="atendimento"),
        ev("cliente", "mensagem_cliente", entrada_projetada={"texto": "oi", "atalho": "Produto com defeito"}),
        ev("orquestrador", "ticket_recebido"),
        ev("classificador", "classificacao", decisao={"areas": ["defeito", "entrega"], "sem_rota": False,
                                                       "baixa_confianca": False}),
        ev("subagente:defeito", "subagente", status="AGUARDANDO_CLIENTE", gaps=[{"tipo": "ausente", "descricao": "x"}],
           chunks=[chunk(1, True), chunk(2, False)], decisao={"status_sugerido": "AGUARDANDO_CLIENTE"}),
        ev("subagente:entrega", "subagente", status="RESOLVIDO", chunks=[chunk(3, True)],
           decisao={"status_sugerido": "RESOLVIDO"}),
        ev("compositor", "composicao", status="AGUARDANDO_CLIENTE", decisao={"desfecho": "INSTRUCOES"}),
        ev("orquestrador", "status_final", status="AGUARDANDO_CLIENTE"),
        ev("atendimento", "atendimento_decisao", decisao={"acao": "abrir_analise_do_caso"}),
        ev("atendimento", "analise_acionada", status="AGUARDANDO_CLIENTE", decisao={"areas": ["defeito", "entrega"]}),
        ev("atendimento", "entrega_resposta", decisao={"enquadramento": True}),
        ev("orquestrador", "turno_concluido", status="RESPONDIDO",
           decisao={"motivos_pausa": [], "resposta_entregue": True}),
    ]


def linhas(d):
    return [x.strip() for x in d.splitlines()]


def test_fluxo_completo_vira_sequencia_na_ordem_real_do_trace():
    d = diagrama_de_sequencia(turno_com_analise())
    ls = linhas(d)
    assert ls[0] == "sequenceDiagram" and "autonumber" in ls
    ordem = ["Cliente->>Atend: mensagem", "Atend->>Orq:", "Orq->>Clas:", "Clas-->>Orq:", "Orq->>SA_defeito:",
             "SA_defeito-->>Orq:", "Orq->>SA_entrega:", "SA_entrega-->>Orq:", "Orq->>Comp:", "Comp-->>Orq:",
             "Orq-->>Atend:", "Atend-->>Cliente:"]
    pos = [next(i for i, l in enumerate(ls) if l.startswith(p)) for p in ordem]
    assert pos == sorted(pos)


def test_mostra_o_que_realmente_aconteceu_areas_trechos_lacunas_e_atalho():
    d = diagrama_de_sequencia(turno_com_analise())
    assert "áreas: defeito, entrega" in d
    assert "2 trechos (1 citado)" in d and "1 trecho (1 citado)" in d
    assert "lacunas: ausente" in d
    assert "atalho: Produto com defeito" in d
    assert "INSTRUCOES" in d


def test_so_declara_participantes_que_apareceram_no_trace():
    d = diagrama_de_sequencia([ev("cliente", "mensagem_cliente", entrada_projetada={"texto": "oi"}),
                               ev("atendimento", "atendimento_decisao", decisao={"acao": "responder_ao_cliente"})])
    assert "participant Cliente" in d and "participant Atend" in d
    for ausente in ("Clas", "Comp", "SA_", "Op as", "Orq as"):
        assert ausente not in d


def test_resposta_direta_do_agente_e_consulta_de_pedido():
    d = diagrama_de_sequencia([
        ev("cliente", "mensagem_cliente", entrada_projetada={"texto": "onde esta?"}),
        ev("atendimento", "atendimento_decisao", decisao={"acao": "consultar_pedido", "encontrado": True}),
        ev("atendimento", "atendimento_decisao", decisao={"acao": "responder_ao_cliente", "dado_faltante": "numero do pedido"}),
        ev("orquestrador", "turno_concluido", status="RESPONDIDO", decisao={"motivos_pausa": [], "resposta_entregue": True})])
    assert "Atend->>Atend: consultar pedido (encontrado)" in d
    assert "dado faltante: numero do pedido" in d
    assert "Orq" not in d.replace("Orq as", "")        # nenhuma analise foi aberta


def test_pausa_aciona_o_operador_com_os_motivos_reais():
    d = diagrama_de_sequencia([
        ev("cliente", "mensagem_cliente", entrada_projetada={"texto": "x"}),
        ev("orquestrador", "turno_concluido", status="AGUARDANDO_OPERADOR",
           decisao={"motivos_pausa": ["multiarea", "baixa_confianca"], "resposta_entregue": False})])
    assert "Atend-)Op: caso pausado: multiarea, baixa_confianca" in d
    assert "Atend-->>Cliente" not in d


def test_erro_do_fluxo_entregue_e_pausado_aparecem_os_dois():
    d = diagrama_de_sequencia([
        ev("compositor", "composicao", erros=["avisos insuficientes"], status="ERRO"),
        ev("orquestrador", "turno_concluido", status="AGUARDANDO_OPERADOR", erros=["x"],
           decisao={"motivos_pausa": ["status_erro"], "resposta_entregue": True})])
    assert "Comp--xOrq: erro: avisos insuficientes" in d
    assert "Atend-->>Cliente" in d and "Atend-)Op: caso pausado: status_erro" in d


def test_falhas_em_cada_etapa_sao_mostradas_nunca_omitidas():
    d = diagrama_de_sequencia([
        ev("classificador", "classificacao", erros=["tool invalida"]),
        ev("subagente:troca", "subagente", erros=["sem parecer"]),
        ev("atendimento", "atendimento_decisao", erros=["modelo nao chamou tool"], status="ERRO"),
        ev("atendimento", "entrega_resposta", erros=["enquadramento descartado: x"], decisao={"enquadramento": False})])
    for esperado in ("Clas--xOrq: erro: tool invalida", "SA_troca--xOrq: erro: sem parecer",
                     "FALHA: modelo nao chamou tool", "enquadramento descartado"):
        assert esperado in d


def test_classificacao_sem_rota_e_baixa_confianca():
    d = diagrama_de_sequencia([ev("classificador", "classificacao", decisao={"areas": [], "sem_rota": True}),
                               ev("classificador", "classificacao", decisao={"areas": ["troca"], "sem_rota": False,
                                                                              "baixa_confianca": True})])
    assert "sem rota" in d and "baixa confiança" in d


def test_acoes_do_operador_aparecem_com_autor_e_justificativa():
    d = diagrama_de_sequencia([ev("operador:maria", "acao_operador",
                                  decisao={"tipo": "APROVAR", "justificativa": "resposta correta"})])
    assert "Op->>Atend: APROVAR (maria): resposta correta" in d


def test_resultado_retido_por_concorrencia():
    d = diagrama_de_sequencia([ev("orquestrador", "resultado_retido_por_concorrencia")])
    assert "resposta retida" in d


def test_etapa_desconhecida_nao_some_do_diagrama():
    d = diagrama_de_sequencia([ev("orquestrador", "etapa_do_futuro")])
    assert "etapa_do_futuro" in d


def test_sem_eventos_gera_diagrama_valido_e_avisa():
    d = diagrama_de_sequencia([])
    assert d.startswith("sequenceDiagram") and "Nenhum evento" in d


def test_o_fluxo_da_fase_1_nao_vira_um_turno_novo():
    """O fluxo grava com execucao propria, mas pertence ao turno do cliente que o acionou."""
    evs = [ev("cliente", "mensagem_cliente", execucao="A", entrada_projetada={"texto": "1"}),
           ev("orquestrador", "ticket_recebido", execucao="B"), ev("classificador", "classificacao", execucao="B"),
           ev("atendimento", "analise_acionada", execucao="A", status="RESPONDIDO"),
           ev("cliente", "mensagem_cliente", execucao="C", entrada_projetada={"texto": "2"})]
    d = diagrama_de_sequencia(evs)
    assert d.count("turno") == 2 and "turno 1" in d and "turno 2" in d
    assert d.index("turno 1") < d.index("Orq->>Clas") < d.index("turno 2")


def test_varios_turnos_sao_separados():
    d = diagrama_de_sequencia([ev("cliente", "mensagem_cliente", execucao="a", entrada_projetada={"texto": "1"}),
                               ev("cliente", "mensagem_cliente", execucao="b", entrada_projetada={"texto": "2"})])
    assert "turno 1" in d and "turno 2" in d
    assert "turno" not in diagrama_de_sequencia([ev("cliente", "mensagem_cliente", entrada_projetada={"texto": "1"})])


# ---------- texto livre nunca pode injetar sintaxe ----------
PERMITIDO = re.compile(
    r"^(sequenceDiagram|autonumber|participant \w+ as [^;\n]+|Note over [\w,]+: [^\n]*|\w+(->>|-->>|--x|-\))\w+: [^\n]*)$")


def test_texto_do_cliente_ou_do_modelo_nao_injeta_linhas_nem_sintaxe_mermaid():
    ataque = "x\nOp->>Cliente: invadido; Note over Op: pwn #59; <script>alert(1)</script> %% fim \"aspas\""
    d = diagrama_de_sequencia([
        ev("cliente", "mensagem_cliente", entrada_projetada={"texto": ataque, "atalho": ataque}),
        ev("compositor", "composicao", erros=[ataque]),
        ev("subagente:defeito", "subagente", erros=[ataque], gaps=[{"tipo": ataque}]),
        ev("atendimento", "atendimento_decisao", decisao={"acao": "responder_ao_cliente", "dado_faltante": ataque}),
        ev("orquestrador", "turno_concluido", decisao={"motivos_pausa": [ataque], "resposta_entregue": False}),
        ev("operador:" + ataque, "acao_operador", decisao={"tipo": ataque, "justificativa": ataque})])
    for l in linhas(d):
        assert PERMITIDO.match(l), l
    assert not any(l.startswith("Op->>Cliente") for l in linhas(d))
    corpo = "\n".join(l.split(": ", 1)[-1] for l in linhas(d))
    assert "<" not in corpo and ";" not in corpo and "#" not in corpo and "%%" not in corpo


def test_area_hostil_no_nome_do_agente_nao_vira_identificador_perigoso():
    d = diagrama_de_sequencia([ev("subagente:a b;c\nNote over X", "subagente")])
    for l in linhas(d):
        assert PERMITIDO.match(l), l


def test_rotulos_longos_sao_truncados():
    d = diagrama_de_sequencia([ev("compositor", "composicao", erros=["e" * 5000])])
    assert max(len(l) for l in linhas(d)) < 300


def test_verificacao_da_rota_na_base_mostra_casos_e_conflitos_ou_erro():
    ok = ev("orquestrador", "verificacao_base", chunks=[chunk(1, False), chunk(2, False)],
            gaps=[{"tipo": "conflitante", "descricao": "x"}], decisao={"areas": ["entrega"]})
    d = diagrama_de_sequencia([ok])
    assert "rota conferida na base: 2 casos" in d and "conflitante" in d
    falha = ev("orquestrador", "verificacao_base", erros=["indice corrompido"], decisao={"areas": ["entrega"]})
    assert "indice corrompido" in diagrama_de_sequencia([falha])
