"""Relatório de economia para o empresário (REQ-66 a REQ-68)."""

from decimal import Decimal

import pytest

from copiloto import lote as lt
from copiloto import relatorio


def pronto(receitas=None):
    """Exemplo de 34 produtos com a fila decidida e os aprovados conferidos."""
    itens = lt.preparar(lt.ler_planilha(lt.CADASTRO_EXEMPLO.read_bytes(), lt.CADASTRO_EXEMPLO.name))
    lt.classificar_lote(itens, "SIMULADA")
    for i in itens:
        i.receita = None
        if not i.decisao:
            assert lt.aplicar_decisao(i, "PADRAO") is None
    for codigo, valor in (receitas or {}).items():
        next(i for i in itens if i.codigo == codigo).receita = Decimal(valor)
    return itens


def grupo(r, cat):
    return next(g for g in r["grupos"] if g["categoria"] == cat)


def test_REQ66_contagem_por_enquadramento():
    r = relatorio.montar(pronto(), conferidos=True)
    assert r["total_produtos"] == 34
    assert sum(g["quantidade"] for g in r["grupos"]) == 34
    assert grupo(r, "ALIQUOTA_ZERO")["quantidade"] == 10 and grupo(r, "REDUCAO_60")["quantidade"] == 10


def test_REQ66_economia_pela_receita_de_cada_produto():
    itens = pronto({"1001": "1000", "1033": "500"})        # arroz (zero) e um produto decidido como cheio
    oleo = next(i for i in itens if i.decisao == "REDUCAO_60")
    oleo.receita = Decimal("1000")
    r = relatorio.montar(itens, conferidos=True)
    zero, r60, cheia = grupo(r, "ALIQUOTA_ZERO"), grupo(r, "REDUCAO_60"), grupo(r, "PADRAO")
    assert r["aliquota_cheia"] == Decimal("11.3")                  # cenário base 2027: CBS 11,2% + IBS 0,1%
    assert (zero["imposto_cheio"], zero["imposto_enquadrado"], zero["economia"]) == (
        Decimal("113.00"), Decimal("0.00"), Decimal("113.00"))
    assert r60["economia"] == Decimal("67.80")                     # paga 40%: economiza 60% de 113
    assert cheia["economia"] == Decimal("0.00") and cheia["imposto_cheio"] == Decimal("56.50")
    assert r["total"]["economia"] == Decimal("180.80") and r["total"]["receita"] == Decimal("2500.00")
    assert zero["economia_2033"] == Decimal("279.10")              # indicativo 2033: 9,21% + 18,7%
    assert zero["sem_receita"] == 9 and r["sem_receita"] == 31


def test_REQ66_regime_especifico_conta_mas_fica_fora_da_soma():
    itens = pronto()
    gasolina = itens[0]
    gasolina.decisao, gasolina.cclasstrib, gasolina.receita = "REGIME_ESPECIFICO", "620001", Decimal("1000")
    r = relatorio.montar(itens, conferidos=True)
    esp = grupo(r, "REGIME_ESPECIFICO")
    assert esp["quantidade"] == 1 and esp["economia"] is None and "regime específico" in esp["motivo"]
    assert r["total"]["receita"] == Decimal("0.00")


def test_REQ67_receita_do_grupo_informada_quando_o_cadastro_nao_tem():
    r = relatorio.montar(pronto(), conferidos=True, receitas_grupo={"ALIQUOTA_ZERO": Decimal("100000")})
    zero = grupo(r, "ALIQUOTA_ZERO")
    assert zero["receita"] == Decimal("100000.00") and zero["receita_informada"] is True
    assert zero["economia"] == Decimal("11300.00")


def test_REQ67_receita_informada_nao_substitui_a_dos_produtos():
    r = relatorio.montar(pronto({"1001": "1000"}), conferidos=True,
                         receitas_grupo={"ALIQUOTA_ZERO": Decimal("100000")})
    zero = grupo(r, "ALIQUOTA_ZERO")
    assert zero["receita"] == Decimal("1000.00") and zero["receita_informada"] is False


def test_REQ68_relatorio_so_com_a_analise_pronta():
    itens = pronto()
    with pytest.raises(relatorio.NaoPronto, match="conferir"):
        relatorio.montar(itens, conferidos=False)
    lt.marcar_duvida(itens[0])
    with pytest.raises(relatorio.NaoPronto, match="contador"):
        relatorio.montar(itens, conferidos=True)


def test_REQ67_receita_informada_de_grupo_sem_produtos_nao_entra():
    itens = pronto()
    for i in itens:
        if i.decisao == "REDUCAO_60":
            i.decisao = "PADRAO"
    r = relatorio.montar(itens, conferidos=True, receitas_grupo={"REDUCAO_60": Decimal("1000000")})
    assert grupo(r, "REDUCAO_60")["quantidade"] == 0 and grupo(r, "REDUCAO_60")["receita_informada"] is False
    assert r["total"]["economia"] == Decimal("0.00")
