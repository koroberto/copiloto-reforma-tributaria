"""Tabela completa de cClassTrib e sugestões na decisão (REQ-77)."""

import csv
import json

from copiloto import tabela_oficial as t
from copiloto.lote import aplicar_decisao, descricao_cclasstrib, preparar


def item(codigo, descricao, ncm):
    return preparar([{"codigo": codigo, "descricao": descricao, "ncm": ncm}])[0]

PASTA = t.PASTA


def test_REQ77_tabela_completa_vem_da_mesma_fonte_oficial_e_so_tem_ibs_cbs_de_nfe():
    origem = json.loads((PASTA / "origem.json").read_text(encoding="utf-8"))
    linhas = list(csv.DictReader(open(PASTA / "cclasstrib.csv", encoding="utf-8")))
    assert origem["linhas_cclasstrib"] == len(linhas) == len(t.tabela_cclasstrib())
    assert all(l["documentos"] and set(l["documentos"].split()) <= {"NF-e", "NFC-e"} for l in linhas)
    assert all(l["cclasstrib"].isdigit() and len(l["cclasstrib"]) == 6 for l in linhas)
    absorvente = t.codigo_oficial("200013")
    assert (absorvente.categoria, absorvente.artigo) == ("ALIQUOTA_ZERO", "Art. 147")
    assert t.codigo_oficial("000001").categoria == "PADRAO"
    assert t.codigo_oficial("200035").categoria == "REDUCAO_60"
    assert t.codigo_oficial("620001").categoria == "REGIME_ESPECIFICO"
    assert t.codigo_oficial("200047").categoria is None          # 40% (bares e restaurantes): fora das opções
    assert t.codigo_oficial("999999") is None
    # todo código da tabela por NCM está na tabela completa, com a mesma redução; a exceção é o 200044
    # (segurança da informação), que a calculadora não aceita em NF-e nem NFC-e
    fora = set()
    for l in csv.DictReader(open(PASTA / "ncm_tratamento.csv", encoding="utf-8")):
        oficial = t.codigo_oficial(l["cclasstrib"])
        if oficial is None:
            fora.add(l["cclasstrib"])
        else:
            assert oficial.reducao_pct == float(l["reducao_pct"])
    assert fora == {"200044"}


def _codigos(cat, descricao, ncm):
    return t.opcoes_cclasstrib(cat, descricao, t.candidatos(ncm), ncm)


def test_REQ77_absorvente_tem_o_codigo_do_art_147_no_topo_da_aliquota_zero():
    zero = _codigos("ALIQUOTA_ZERO", "ABSORVENTE EXTERNO COM ABAS C/8", "96190000")
    assert zero[0]["cclasstrib"] == "200013" and zero[0]["dica_do_ncm"] and zero[0]["parecida"]
    assert not zero[0]["prevista"]                              # a tabela por NCM não liga: precisa de motivo
    assert {o["cclasstrib"] for o in zero} == {c for c, x in t.tabela_cclasstrib().items() if x.categoria == "ALIQUOTA_ZERO"}
    sessenta = _codigos("REDUCAO_60", "ABSORVENTE EXTERNO COM ABAS C/8", "96190000")
    assert sessenta[0]["cclasstrib"] == "200035" and sessenta[0]["prevista"]


def test_REQ77_ordem_previsto_dica_parecido_e_operacao_especifica_no_fim():
    zero = _codigos("ALIQUOTA_ZERO", "DIPIRONA 500MG GOTAS", "30049099")
    cods = [o["cclasstrib"] for o in zero]
    assert cods.index("200009") < cods.index("200003")          # dica pelo capítulo 30 (medicamentos)
    assert next(o for o in zero if o["cclasstrib"] == "200010")["so_na_operacao"]
    frutas = _codigos("ALIQUOTA_ZERO", "BANANA PRATA KG", "08039000")
    assert frutas[0]["cclasstrib"] == "200014" and frutas[0]["prevista"]
    sem_parecido = [o for o in frutas if not (o["prevista"] or o["dica_do_ncm"] or o["parecida"])]
    assert sem_parecido == sorted(sem_parecido, key=lambda o: (bool(o["so_na_operacao"]), o["cclasstrib"]))


def test_REQ77_codigo_inexistente_ou_de_outra_opcao_e_recusado():
    item_ = item("1014", "ABSORVENTE EXTERNO COM ABAS C/8", "96190000")
    assert "não existe na tabela oficial" in aplicar_decisao(item_, "ALIQUOTA_ZERO", "200099")
    assert "outra tributação" in aplicar_decisao(item_, "ALIQUOTA_ZERO", "200035")       # é de 60%
    assert "outra tributação" in aplicar_decisao(item_, "REGIME_ESPECIFICO", "200013")
    assert item_.decisao == "" and item_.cclasstrib == ""


def test_REQ77_fora_da_tabela_por_ncm_exige_motivo_que_vai_para_a_planilha():
    abs_ = item("1014", "ABSORVENTE EXTERNO COM ABAS C/8", "96190000")
    assert "Escreva em Observação" in aplicar_decisao(abs_, "ALIQUOTA_ZERO", "200013")
    assert aplicar_decisao(abs_, "ALIQUOTA_ZERO", "200013", "absorvente, art. 147") is None
    assert (abs_.decisao, abs_.cclasstrib, abs_.observacao) == ("ALIQUOTA_ZERO", "200013", "absorvente, art. 147")
    assert descricao_cclasstrib(abs_) == ("Fornecimento de tampões higiênicos, absorventes higiênicos internos ou "
                                          "externos (Art. 147)", "")
    fralda = item("1013", "FRALDA INFANTIL TAM G C/30", "96190000")
    assert aplicar_decisao(fralda, "REDUCAO_60", "200035") is None              # previsto para o NCM: sem motivo
    gasolina = item("9", "GASOLINA COMUM", "27101259")
    assert aplicar_decisao(gasolina, "REGIME_ESPECIFICO", "620001") is None     # regime específico: sem motivo
    assert aplicar_decisao(gasolina, "REGIME_ESPECIFICO", "") is None           # e o código pode ficar vazio
