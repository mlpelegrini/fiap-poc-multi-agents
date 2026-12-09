"""Regra de 09/12/2026: nenhuma política do IAM em infra/ pode ter action com curinga (nem "*", nem prefixo
como "ec2:Describe*"), e NotAction é proibido (concede tudo que não está na lista)."""
from pathlib import Path

import pytest

from infra.verificar_politicas import ProblemaDePolitica, actions_declaradas, problemas, verificar_pasta

RAIZ = Path(__file__).resolve().parents[2]


def test_extrai_as_actions_de_listas_e_de_concat():
    hcl = '''
      actions = ["ec2:DescribeVpcs", "s3:GetObject"]
      actions = concat([for a in x : "ec2:${a}"], [
        "ecs:RunTask",   # comentário
      ], cond ? ["ecr:PutImage"] : [])
      resources = ["*"]
    '''
    assert actions_declaradas(hcl) == ["ec2:DescribeVpcs", "s3:GetObject", "ecs:RunTask", "ecr:PutImage"]


@pytest.mark.parametrize("hcl, trecho", [
    ('actions = ["*"]', '"*"'),
    ('actions = ["s3:*"]', "s3:*"),
    ('actions = ["ec2:Describe*"]', "ec2:Describe*"),
    ('actions = ["ec2:DescribeVpcs", "iam:Get*"]', "iam:Get*"),
    ('not_actions = ["iam:GetRole"]', "not_actions"),
    ('jsonencode({ Action = "logs:*" })', "logs:*"),
    ('"NotAction": ["s3:GetObject"]', "NotAction"),
])
def test_curinga_ou_notaction_e_recusado(hcl, trecho):
    achados = problemas(hcl)
    assert achados and any(trecho in a for a in achados)


def test_resource_curinga_e_condition_key_nao_sao_actions():
    hcl = '''
      actions   = ["ec2:CreateVpc"]
      resources = ["*", "arn:aws:s3:::quantum-staging-*/*"]
      condition { variable = "aws:RequestedRegion" }
    '''
    assert problemas(hcl) == []


def test_o_terraform_do_repositorio_respeita_a_regra():
    pasta = RAIZ / "infra"
    assert list(pasta.rglob("*.tf")), "sem Terraform em infra/"
    verificar_pasta(pasta)          # levanta ProblemaDePolitica com o arquivo e a action


def test_verificar_pasta_aponta_o_arquivo(tmp_path):
    (tmp_path / "x.tf").write_text('actions = ["iam:*"]', encoding="utf-8")
    with pytest.raises(ProblemaDePolitica, match=r"x\.tf.*iam:\*"):
        verificar_pasta(tmp_path)
