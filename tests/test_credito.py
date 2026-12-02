"""Recuperação de crédito: PIS/Cofins monofásico pago a mais no DAS (REQ-49 a REQ-54)."""

import re
from datetime import date
from decimal import Decimal

import pytest

from copiloto import credito
from tests.test_precos import nota

EMPRESA, CLIENTE = "11111111000111", "33333333000133"


# ---------------------------------------------------------------- classificação pelo NCM

@pytest.mark.parametrize("ncm, status", [
    ("3305.10.00", "MONOFASICO"),     # xampu: Lei 10.147, art. 1º, I, "b"
    ("33072010", "MONOFASICO"),       # desodorante (posição 33.07)
    ("30049099", "MONOFASICO"),       # medicamento (posição 30.04)
    ("40111000", "MONOFASICO"),       # pneu novo
    ("33061000", "NAO"),              # creme dental: 33.06 excluída pela lei
    ("30039056", "NAO"),              # exceção expressa da 30.03
    ("10063021", "NAO"),              # arroz
    ("", "NAO"),
])
def test_REQ49_classificacao_pelo_ncm(ncm, status):
    c = credito.classificar(ncm)
    assert c.status == status
    if status == "MONOFASICO":
        assert c.regra.norma and c.regra.dispositivo and c.regra.url.startswith("http")


def test_REQ49_prefixo_mais_longo_vence():
    c = credito.classificar("30049099")
    assert c.regra.ncm_prefixo == "3004" and "Lei 10.147" in c.regra.norma


@pytest.mark.parametrize("ncm, trecho", [
    ("34011190", "Ex"),               # sabonete: exceto o Ex 01
    ("22021000", "varejista"),        # refrigerante: bebida fria
    ("84139100", "Ex"),               # autopeça só no Ex 01
])
def test_REQ50_a_conferir_com_motivo(ncm, trecho):
    c = credito.classificar(ncm)
    assert c.status == "CONFERIR" and trecho in c.motivo


# ---------------------------------------------------------------- Simples: alíquota efetiva

@pytest.mark.parametrize("anexo, rbt12, faixa, efetiva, pis_cofins", [
    ("I", "180000", 1, "4.0000", "0.6200"),           # 4% × 15,50%
    ("I", "360000", 2, "5.6500", "0.8758"),           # (26.280 − 5.940) / 360.000
    ("I", "4800000", 6, "11.1250", "3.8270"),         # 6ª faixa: Cofins 28,27% + PIS 6,13%
    ("II", "100000", 1, "4.5000", "0.6300"),          # indústria: 11,51% + 2,49%
])
def test_REQ51_aliquota_efetiva_e_parte_de_pis_cofins(anexo, rbt12, faixa, efetiva, pis_cofins):
    r = credito.aliquota(anexo, Decimal(rbt12))
    assert r.faixa.faixa == faixa
    assert r.efetiva == Decimal(efetiva) and r.pis_cofins == Decimal(pis_cofins)
    assert "lcp123" in r.faixa.fonte_url


@pytest.mark.parametrize("rbt12, trecho", [("4800000.01", "limite"), ("0", "receita"), ("-1", "receita")])
def test_REQ52_rbt12_invalida(rbt12, trecho):
    with pytest.raises(credito.CreditoErro, match=trecho):
        credito.aliquota("I", Decimal(rbt12))


# ---------------------------------------------------------------- análise das notas

def item(cod, desc, ncm, cfop, valor):
    return (cod, desc, ncm, cfop, "1", valor, "UN", "SEM GTIN", "0", "0", "0", "0")


def venda(n, emissao, itens):
    """Nota de venda da EMPRESA com a data de emissão trocada."""
    nome, xml = nota(EMPRESA, CLIENTE, itens, n=n)
    return nome, re.sub(rb"<dhEmi>[^<]*</dhEmi>", b"<dhEmi>" + emissao.encode() + b"</dhEmi>", xml)


def cenario():
    return [
        venda(1, "2026-10-15T10:00:00-03:00", [item("X1", "XAMPU 400ML", "33051000", "5102", "1000.00"),
                                                item("A1", "ARROZ 5KG", "10063021", "5102", "500.00"),
                                                item("C1", "CREME DENTAL", "33061000", "5102", "200.00"),
                                                item("R1", "REFRIGERANTE 2L", "22021000", "5102", "300.00")]),
        venda(2, "2026-11-03T10:00:00-03:00", [item("X1", "XAMPU 400ML", "33051000", "5102", "500.00"),
                                                item("X1", "XAMPU 400ML", "33051000", "5202", "100.00")]),  # devolução
        venda(3, "2021-11-20T10:00:00-03:00", [item("X1", "XAMPU 400ML", "33051000", "5102", "999.00")]),   # prescrita
        venda(4, "2021-12-10T10:00:00-03:00", [item("X1", "XAMPU 400ML", "33051000", "5102", "400.00")]),   # prescreve logo
        venda(5, "2027-01-05T10:00:00-03:00", [item("X1", "XAMPU 400ML", "33051000", "5102", "800.00")]),   # sem PIS/Cofins
    ]


def test_REQ53_receita_monofasica_e_valor_estimado():
    r = credito.analisar(cenario(), "I", Decimal("180000"), hoje=date(2026, 12, 2))
    assert r.receita_monofasica == Decimal("1900.00")           # 1000 + 500 + 400 (devolução, arroz e creme fora)
    assert r.receita_a_conferir == Decimal("300.00")            # refrigerante
    assert r.valor_estimado == Decimal("11.78")                 # 1900 × 0,62%
    assert r.valor_a_conferir == Decimal("1.86")                # 300 × 0,62%
    xampu = next(p for p in r.produtos if p.codigo == "X1")
    assert xampu.status == "MONOFASICO" and xampu.receita == Decimal("1900.00") and "10.147" in xampu.norma
    assert [c.competencia for c in r.competencias] == ["2021-12", "2026-10", "2026-11"]


def test_REQ54_prescricao_2027_e_alerta_de_prazo():
    r = credito.analisar(cenario(), "I", Decimal("180000"), hoje=date(2026, 12, 2))
    assert r.fora_prescritas == 1 and r.fora_2027 == 1
    dez21 = next(c for c in r.competencias if c.competencia == "2021-12")
    assert dez21.prazo_final == date(2026, 12, 31) and dez21.prescreve_em_breve
    assert any("prescrev" in a for a in r.avisos) and any("2027" in a for a in r.avisos)
    assert not next(c for c in r.competencias if c.competencia == "2026-11").prescreve_em_breve


def test_REQ53_so_vendas_da_propria_empresa():
    de_terceiro = nota("99999999000199", CLIENTE, [item("X9", "XAMPU", "33051000", "5102", "700.00")], n=9)
    r = credito.analisar(cenario() + [de_terceiro], "I", Decimal("180000"), hoje=date(2026, 12, 2))
    assert r.receita_monofasica == Decimal("1900.00") and r.notas_ignoradas == 1


def test_REQ53_REQ54_exemplo_ficticio_do_mercadinho():
    arquivos = credito.arquivos_exemplo()
    assert len(arquivos) == 61
    rbt12 = credito.rbt12_das_notas(arquivos)
    r = credito.analisar(arquivos, "I", rbt12, hoje=date(2026, 12, 2))
    assert r.cnpj_empresa == "00000000000000" and r.aliquota.faixa.faixa == 3
    assert r.fora_prescritas == 1 and r.competencias[0].competencia == "2021-12" and r.competencias[0].prescreve_em_breve
    assert {p.status for p in r.produtos} == {"MONOFASICO", "CONFERIR", "NAO"}
    assert r.valor_estimado > 0 and r.valor_a_conferir > 0


@pytest.mark.parametrize("texto, valor", [("672.079,63", "672079.63"), ("672079.63", "672079.63"),
                                          ("R$ 1.200.000", "1200000"), ("250000", "250000")])
def test_REQ51_rbt12_no_formato_brasileiro(texto, valor):
    assert credito.ler_valor(texto) == Decimal(valor)


def test_REQ52_rbt12_ilegivel():
    with pytest.raises(credito.CreditoErro, match="receita"):
        credito.ler_valor("muito")
