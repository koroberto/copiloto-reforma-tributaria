"""Envio da análise a um ERP, simulado (REQ-68, REQ-69)."""

import pytest

from copiloto import erp
from copiloto import lote as lt
from tests.test_relatorio import pronto


def test_REQ69_envia_valida_e_devolve_protocolo():
    itens = pronto()
    itens[0].codigo = ""                                      # sem código: o ERP não sabe qual produto atualizar
    estado = {}
    e = erp.enviar(itens, "omie", estado, conferidos=True)
    assert e["protocolo"] and e["erp"] == "Omie (simulado)"
    assert (e["atualizados"], e["sem_mudanca"], e["erros"]) == (33, 0, 1)
    erro = next(r for r in e["resultados"] if r["situacao"] == "ERRO")
    assert "sem código" in erro["motivo"]
    assert estado[itens[1].codigo] == itens[1].cclasstrib
    assert e["exemplo_payload"]["cClassTrib"] == itens[1].cclasstrib


def test_REQ69_cclasstrib_invalido_vira_erro():
    itens = pronto()
    itens[1].cclasstrib = "12"
    e = erp.enviar(itens, "bling", {}, conferidos=True)
    assert e["erros"] == 1 and "6 dígitos" in next(r for r in e["resultados"] if r["situacao"] == "ERRO")["motivo"]


def test_REQ69_reenviar_da_sem_mudanca():
    itens, estado = pronto(), {}
    erp.enviar(itens, "omie", estado, conferidos=True)
    e2 = erp.enviar(itens, "omie", estado, conferidos=True)
    assert (e2["atualizados"], e2["sem_mudanca"]) == (0, 34)


def test_REQ68_nao_envia_sem_a_analise_pronta():
    itens = pronto()
    with pytest.raises(erp.NaoPronto):
        erp.enviar(itens, "omie", {}, conferidos=False)


def test_REQ69_erp_desconhecido():
    with pytest.raises(ValueError):
        erp.enviar(pronto(), "sap", {}, conferidos=True)


def test_REQ69_codigo_repetido_com_cclasstrib_diferente_vira_erro():
    itens, estado = pronto(), {}
    itens[1].codigo = itens[0].codigo                       # dois produtos com o mesmo código
    itens[1].cclasstrib = "000001" if itens[0].cclasstrib != "000001" else "200003"
    e = erp.enviar(itens, "omie", estado, conferidos=True)
    erros = [r for r in e["resultados"] if r["situacao"] == "ERRO"]
    assert len(erros) == 2 and all("repetido" in r["motivo"] for r in erros)
    assert itens[0].codigo not in estado
