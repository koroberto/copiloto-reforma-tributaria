"""Preço médio, custo médio e carga atual por produto, a partir dos XMLs (REQ-26 a REQ-30)."""

from decimal import Decimal

from copiloto import precos

EMPRESA, FORNECEDOR, CLIENTE = "11111111000111", "22222222000122", "33333333000133"


def nota(emit, dest, itens, tpnf="1", n=1):
    """XML mínimo de NF-e. itens: (cProd, xProd, NCM, CFOP, qCom, vProd, uCom, cEAN, vICMS, vPIS, vCOFINS, vIPI)."""
    dets = ""
    for i, (cod, desc, ncm, cfop, q, v, un, ean, icms, pis, cof, ipi) in enumerate(itens, 1):
        dets += f"""<det nItem="{i}"><prod><cProd>{cod}</cProd><cEAN>{ean}</cEAN><xProd>{desc}</xProd><NCM>{ncm}</NCM>
<CFOP>{cfop}</CFOP><uCom>{un}</uCom><qCom>{q}</qCom><vProd>{v}</vProd></prod><imposto>
<ICMS><ICMS00><vICMS>{icms}</vICMS></ICMS00></ICMS><IPI><IPITrib><vIPI>{ipi}</vIPI></IPITrib></IPI>
<PIS><PISAliq><vPIS>{pis}</vPIS></PISAliq></PIS><COFINS><COFINSAliq><vCOFINS>{cof}</vCOFINS></COFINSAliq></COFINS>
</imposto></det>"""
    dest_doc = f"<CNPJ>{dest}</CNPJ>" if dest else "<CPF>12345678909</CPF>"
    xml = f"""<?xml version="1.0"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe><infNFe Id="NFe{n:044d}">
<ide><tpNF>{tpnf}</tpNF><dhEmi>2026-10-0{n % 9 + 1}T10:00:00-03:00</dhEmi></ide>
<emit><CNPJ>{emit}</CNPJ><enderEmit><UF>SP</UF></enderEmit></emit>
<dest>{dest_doc}<enderDest><UF>SP</UF></enderDest></dest>{dets}</infNFe></NFe></nfeProc>"""
    return (f"nota{n}.xml", xml.encode())


ARROZ_VENDA = ("A1", "ARROZ 5KG", "10063021", "5102", "10", "300.00", "FD", "7891234567895", "36.00", "1.95", "9.00", "0")
ARROZ_COMPRA = ("F-99", "ARROZ T1 5KG", "10063021", "5102", "20", "400.00", "FD", "7891234567895", "48.00", "0", "0", "0")


def cenario():
    return [
        nota(EMPRESA, CLIENTE, [ARROZ_VENDA], n=1),
        nota(EMPRESA, "", [("A1", "ARROZ 5KG", "10063021", "5102", "5", "160.00", "FD", "7891234567895",
                            "19.20", "1.04", "4.80", "0")], n=2),
        nota(FORNECEDOR, EMPRESA, [ARROZ_COMPRA], n=3),
    ]


def test_REQ26_descobre_a_empresa_e_separa_entradas_e_saidas():
    r = precos.analisar(cenario())
    assert r.cnpj_empresa == EMPRESA
    assert r.notas_saida == 2 and r.notas_entrada == 1


def test_REQ26_nota_sem_a_empresa_fica_fora_com_aviso():
    outra = nota(FORNECEDOR, CLIENTE, [ARROZ_VENDA], n=4)
    r = precos.analisar(cenario() + [outra])
    assert r.notas_ignoradas == 1 and any("não aparece" in a for a in r.avisos)


def test_REQ27_preco_medio_e_carga_atual_por_produto():
    arroz = precos.analisar(cenario()).produtos["A1"]
    assert arroz.quantidade == Decimal("15") and arroz.receita == Decimal("460.00")
    assert arroz.preco_medio == Decimal("30.6667")             # 460 / 15, quatro casas
    assert arroz.icms == Decimal("55.20") and arroz.pis + arroz.cofins == Decimal("16.79")
    assert arroz.carga_atual_pct == Decimal("15.65")           # (55.20 + 16.79) / 460


def test_REQ27_venda_com_st_entra_e_transferencia_nao():
    st = ("B2", "REFRIGERANTE 2L", "22021000", "5405", "6", "60.00", "UN", "", "0", "0", "0", "0")
    transf = ("B2", "REFRIGERANTE 2L", "22021000", "5409", "100", "900.00", "UN", "", "0", "0", "0", "0")
    r = precos.analisar(cenario() + [nota(EMPRESA, CLIENTE, [st, transf], n=5)])
    assert r.produtos["B2"].quantidade == Decimal("6")


def test_REQ28_devolucao_e_bonificacao_ficam_fora_e_contadas():
    devol = ("A1", "ARROZ 5KG", "10063021", "5202", "2", "60.00", "FD", "7891234567895", "0", "0", "0", "0")
    bonif = ("A1", "ARROZ 5KG", "10063021", "5910", "1", "30.00", "FD", "7891234567895", "0", "0", "0", "0")
    r = precos.analisar(cenario() + [nota(EMPRESA, FORNECEDOR, [devol, bonif], n=6)])
    assert r.produtos["A1"].quantidade == Decimal("15")
    assert r.itens_fora == 2 and any("2 itens" in a for a in r.avisos)


def test_REQ29_custo_medio_e_margem_pelo_gtin():
    arroz = precos.analisar(cenario()).produtos["A1"]
    assert arroz.custo_medio == Decimal("20.0000")             # 400 / 20
    assert arroz.margem_bruta_pct == Decimal("34.78")          # (30.6667 - 20) / 30.6667
    assert arroz.motivo_sem_custo == ""


def test_REQ29_ipi_da_compra_entra_no_custo():
    compra = ("F-1", "FURADEIRA", "84672100", "6102", "2", "200.00", "UN", "7890000000017", "0", "0", "0", "20.00")
    venda = ("F", "FURADEIRA 500W", "84672100", "5102", "1", "180.00", "UN", "7890000000017", "0", "0", "0", "0")
    r = precos.analisar([nota(FORNECEDOR, EMPRESA, [compra], n=7), nota(EMPRESA, CLIENTE, [venda], n=8),
                         nota(EMPRESA, CLIENTE, [venda], n=9)])
    assert r.produtos["F"].custo_medio == Decimal("110.0000")  # (200 + 20) / 2


def test_REQ30_sem_compra_ou_unidade_diferente_deixa_em_branco_com_motivo():
    sem_gtin = ("C3", "PRODUTO SEM CODIGO DE BARRAS", "39241000", "5102", "1", "10.00", "UN", "SEM GTIN", "0", "0", "0", "0")
    em_caixa = ("F-2", "SABONETE CX 12", "34011190", "5102", "1", "24.00", "CX", "7890000000024", "0", "0", "0", "0")
    unidade = ("S1", "SABONETE 90G", "34011190", "5102", "12", "36.00", "UN", "7890000000024", "0", "0", "0", "0")
    r = precos.analisar(cenario() + [nota(EMPRESA, CLIENTE, [sem_gtin, unidade], n=10),
                                     nota(FORNECEDOR, EMPRESA, [em_caixa], n=11)])
    c3, s1 = r.produtos["C3"], r.produtos["S1"]
    assert c3.custo_medio is None and c3.margem_bruta_pct is None and "código de barras" in c3.motivo_sem_custo
    assert s1.custo_medio is None and "CX" in s1.motivo_sem_custo and "UN" in s1.motivo_sem_custo


def test_REQ30_gtin_vendido_sem_compra():
    r = precos.analisar([nota(EMPRESA, CLIENTE, [ARROZ_VENDA], n=1), nota(FORNECEDOR, EMPRESA, [], n=3)])
    assert "Nenhuma compra" in r.produtos["A1"].motivo_sem_custo
