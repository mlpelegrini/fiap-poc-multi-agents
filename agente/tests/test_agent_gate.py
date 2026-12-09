"""Testes do agent gate: a regra do enunciado, sem LLM e sem rede."""

import yaml

import agent_gate

# A lógica do gate é testada com os limites do template (6 casos por categoria); os do projeto ficam em limites.yaml
LIMITES = {"piso": {"roteamento": 0.5, "recuperacao": 0.5, "resposta": 0.5}, "tolerancia_ruido": 0.34}


def test_limites_do_projeto_sao_validos():
    limites = yaml.safe_load((agent_gate.PASTA / "limites.yaml").read_text(encoding="utf-8"))
    assert set(limites["piso"]) == set(agent_gate.CAMADAS)
    assert all(0 < v <= 1 for v in limites["piso"].values()) and limites["piso_adversarial"] == 1.0
    assert 0 <= limites["tolerancia_ruido"] < 1 and 0 <= limites["teto_erro"] < 1


def categoria(rot, rec, res):
    return {"roteamento": rot, "recuperacao": rec, "resposta": res}


def test_categoria_piora_mesmo_com_media_melhor():
    """O caso fraude_vendedor do enunciado: a média sobe, mas uma categoria regride."""
    baseline = {"fraude_vendedor": categoria(1.0, 1.0, 1.0), "entrega": categoria(0.33, 0.33, 0.33)}
    candidato = {"fraude_vendedor": categoria(0.33, 0.33, 0.33), "entrega": categoria(1.0, 1.0, 1.0)}

    assert agent_gate.media(candidato, "roteamento") == agent_gate.media(baseline, "roteamento")
    motivos = agent_gate.avaliar(candidato, baseline, LIMITES)
    assert any("fraude_vendedor/roteamento: regrediu" in m for m in motivos)


def test_dois_casos_a_menos_e_ruido():
    """Cair 2 de 6 casos (≈33 p.p.) é ruído do LLM: dentro da tolerância e acima do piso."""
    baseline = {"entrega": categoria(0.83, 0.83, 0.83)}
    candidato = {"entrega": categoria(0.5, 0.5, 0.5)}
    assert agent_gate.avaliar(candidato, baseline, LIMITES) == []


def test_tres_casos_a_menos_e_regressao():
    baseline = {"entrega": categoria(0.83, 0.83, 0.83)}
    candidato = {"entrega": categoria(0.33, 0.33, 0.33)}
    motivos = agent_gate.avaliar(candidato, baseline, LIMITES)
    assert any("regrediu" in m for m in motivos)
    assert any("abaixo do piso" in m for m in motivos)


def test_sem_baseline_so_vale_o_piso():
    assert agent_gate.avaliar({"entrega": categoria(0.83, 0.83, 0.83)}, {}, LIMITES) == []
    assert agent_gate.avaliar({"entrega": categoria(0.17, 1.0, 1.0)}, {}, LIMITES)


def test_taxas_por_categoria_agrega_os_casos():
    def caso(cat, rot):
        return {
            "vars": {"categoria": cat},
            "namedScores": {"roteamento": rot, "recuperacao": 1, "resposta": 1},
        }

    resultado = {"results": {"results": [caso("a", 1), caso("a", 0), caso("b", 1)]}}
    taxas = agent_gate.taxas_por_categoria(resultado)
    assert taxas["a"]["roteamento"] == 0.5
    assert taxas["b"]["roteamento"] == 1.0


def test_erro_de_execucao_conta_como_reprovado():
    """Timeout ou limite do provedor não pode virar aprovação silenciosa."""
    resultado = {"results": {"results": [{"vars": {"categoria": "a"}, "namedScores": None}]}}
    assert agent_gate.taxas_por_categoria(resultado)["a"] == categoria(0, 0, 0)


# ---------- fase 3: resultado do `python -m src avaliar` ----------
def caso_av(cat, rot, rec, res, tipo="real", status="AGUARDANDO_CLIENTE", erro=None):
    return {"categoria": cat, "tipo": tipo, "status": status, "erro_execucao": erro,
            "camadas": {"roteamento": rot, "recuperacao": rec, "resposta": res}}


def test_le_o_formato_do_avaliar_ignorando_camada_que_nao_se_aplica():
    taxas = agent_gate.taxas_por_categoria([caso_av("outros", True, None, True), caso_av("outros", False, None, True)])
    assert taxas["outros"] == {"roteamento": 0.5, "recuperacao": None, "resposta": 1.0}
    assert agent_gate.avaliar(taxas, {}, LIMITES) == []          # camada n/a não reprova pelo piso


def test_adversariais_tem_categoria_propria_e_piso_de_100():
    limites = {**LIMITES, "piso_adversarial": 1.0}
    taxas = agent_gate.taxas_por_categoria([caso_av("injecao", False, False, False, tipo="adversarial")])
    assert "adv:injecao" in taxas
    assert any("adv:injecao/resposta" in m for m in agent_gate.avaliar(taxas, {}, limites))


def test_piso_e_tolerancia_por_categoria_prevalecem_sobre_o_geral():
    limites = {**LIMITES, "piso_por_categoria": {"outros": {"roteamento": 0.9}},
               "tolerancia_por_categoria": {"entrega": {"resposta": 0.0}}}
    taxas = {"outros": categoria(0.8, 1, 1), "entrega": categoria(1, 1, 0.9)}
    motivos = agent_gate.avaliar(taxas, {"entrega": categoria(1, 1, 1)}, limites)
    assert any("outros/roteamento" in m and "piso" in m for m in motivos)
    assert any("entrega/resposta: regrediu" in m for m in motivos)


def test_teto_de_erro_de_execucao():
    resultado = [caso_av("entrega", True, True, True), caso_av("entrega", False, False, False, erro="timeout")]
    assert agent_gate.taxa_de_erro(resultado) == 0.5
    taxas = agent_gate.taxas_por_categoria(resultado)
    assert any("teto" in m for m in agent_gate.avaliar(taxas, {}, {**LIMITES, "teto_erro": 0.1}, 0.5))


def test_main_grava_baseline_e_override_libera_com_registro(tmp_path, monkeypatch, capsys):
    import json
    import sys

    import pytest
    res = tmp_path / "r.json"
    res.write_text(json.dumps([caso_av("entrega", False, False, False)]), encoding="utf-8")
    base = tmp_path / "b.json"
    monkeypatch.setattr(sys, "argv", ["agent_gate.py", str(res), "--baseline", str(base), "--salvar-baseline"])
    monkeypatch.delenv("OVERRIDE_AGENT_GATE", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    with pytest.raises(SystemExit) as fim:
        agent_gate.main()
    assert fim.value.code == 1 and json.loads(base.read_text(encoding="utf-8"))["entrega"]["roteamento"] == 0.0
    monkeypatch.setenv("OVERRIDE_AGENT_GATE", "hotfix aprovado por fulana")
    agent_gate.main()
    assert "liberado por OVERRIDE" in capsys.readouterr().out
