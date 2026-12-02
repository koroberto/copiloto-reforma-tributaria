"""Gera o exemplo FICTÍCIO da recuperação de crédito: notas de venda de um mercadinho com drogaria no Simples.

Uma nota por mês (vendas do mês somadas por produto), de nov/2021 a nov/2026, com valores determinísticos. Mostra os
três casos de prazo (nov/2021 já prescrito, dez/2021 prescrevendo em 31/12/2026, o resto no prazo) e os três de
classificação (monofásico, a conferir, não monofásico). CNPJ e nomes inventados.

Uso: python scripts/gerar_exemplo_credito.py   →   exemplos/credito-simples/*.xml
"""

from __future__ import annotations

import math
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SAIDA = RAIZ / "exemplos" / "credito-simples"
CNPJ = "00000000000000"          # fictício: só zeros (não é CNPJ de nenhuma empresa)

# código, descrição, NCM, receita média mensal (R$); faturamento de ~R$ 670 mil/ano (3ª faixa do Anexo I)
PRODUTOS = [
    ("1101", "XAMPU ANTICASPA 400ML", "33051000", 6600),
    ("1102", "DESODORANTE AEROSOL 150ML", "33072010", 4500),
    ("1103", "ANALGESICO DIPIRONA 500MG C/10", "30049099", 9000),
    ("1104", "ESCOVA DENTAL MACIA", "96032100", 1200),
    ("1105", "SABONETE EM BARRA 90G", "34011190", 1800),
    ("1106", "REFRIGERANTE COLA 2L", "22021000", 7500),
    ("1107", "CREME DENTAL 90G", "33061000", 2700),
    ("1108", "ARROZ BRANCO TIPO 1 5KG", "10063021", 9000),
    ("1109", "BISCOITO RECHEADO 130G", "19053100", 3600),
]


def meses():
    ano, mes = 2021, 11
    while (ano, mes) <= (2026, 11):
        yield ano, mes
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)


def xml(n: int, ano: int, mes: int) -> str:
    dets = ""
    for i, (cod, desc, ncm, media) in enumerate(PRODUTOS, 1):
        fator = 1 + 0.15 * math.sin((n + i) / 2) + 0.004 * n          # sazonal + crescimento
        valor = round(media * fator, 2)
        dets += (f'<det nItem="{i}"><prod><cProd>{cod}</cProd><cEAN>SEM GTIN</cEAN><xProd>{desc}</xProd>'
                 f'<NCM>{ncm}</NCM><CFOP>5102</CFOP><uCom>UN</uCom><qCom>1</qCom><vProd>{valor:.2f}</vProd></prod>'
                 '<imposto><ICMS><ICMSSN102><CSOSN>102</CSOSN></ICMSSN102></ICMS></imposto></det>')
    chave = f"35{ano % 100:02d}{mes:02d}{CNPJ}65001{n:09d}1{n:08d}0"[:44].ljust(44, "0")
    return (f'<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="http://www.portalfiscal.inf.br/nfe"><NFe>'
            f'<infNFe Id="NFe{chave}"><ide><tpNF>1</tpNF><dhEmi>{ano}-{mes:02d}-28T18:00:00-03:00</dhEmi></ide>'
            f'<emit><CNPJ>{CNPJ}</CNPJ><xNome>MERCADINHO E DROGARIA EXEMPLO LTDA (FICTICIO)</xNome>'
            f'<enderEmit><UF>SP</UF></enderEmit></emit>'
            f'<dest><CPF>00000000000</CPF><xNome>CONSUMIDOR FINAL (VENDAS DO MES)</xNome><enderDest><UF>SP</UF>'
            f'</enderDest></dest>{dets}</infNFe></NFe></nfeProc>')


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    for velho in SAIDA.glob("*.xml"):
        velho.unlink()
    for n, (ano, mes) in enumerate(meses(), 1):
        (SAIDA / f"venda-{ano}-{mes:02d}.xml").write_text(xml(n, ano, mes), encoding="utf-8")
    print(f"{n} notas em {SAIDA}")


if __name__ == "__main__":
    main()
