"""Omie de demonstração (REQ-76): responde como a API do Omie, com o catálogo de um mercado fictício.

Serve para testar e apresentar o fluxo inteiro (integração → busca → análise → relatório → envio ao ERP) sem a
chave de uma empresa real e sem acessar a internet. As respostas seguem o formato da documentação oficial
(https://app.omie.com.br/api/v1/geral/produtos/, conferida em 09/12/2026):

- ListarProdutos devolve pagina, total_de_paginas, registros, total_de_registros e produto_servico_cadastro;
  cada produto traz codigo_produto (id do Omie), codigo_produto_integracao, codigo, descricao, unidade, ncm
  (gravado com pontos, 9999.99.99), ean, valor_unitario, tipoItem (tipo do item no SPED), inativo (S/N) etc.
- ListarProdutosResumido devolve a lista em produto_servico_resumido (codigo_produto, codigo_produto_integracao,
  codigo, descricao, valor_unitario).
- registros_por_pagina vai até 100 (acima disso, ou sem valor, vale 100).
- filtrar_apenas_omiepdv é "S" quando não vem: aí só voltam os produtos do PDV. Para o catálogo inteiro, "N".

O catálogo tem as 34 mercadorias do cadastro de exemplo (as mesmas descrições e NCM, inclusive os erros de
propósito: NCM vazio, curto ou trocado), a versão antiga e fora de linha de cada uma, e itens que a empresa não
revende (uso e consumo, imobilizado, embalagem, serviço). Assim aparecem as duas páginas, o filtro do que fica
de fora e a fila de revisão. Os códigos de barras usam o prefixo 200, de circulação restrita: não existem fora
da loja, então não coincidem com produtos reais.
"""

from __future__ import annotations

import copy
import csv
import io
from functools import lru_cache

from copiloto import lote as lt
from copiloto import omie

EMPRESA = "Mercado Bom Preço (fictício)"
MAXIMO_POR_PAGINA = 100

# preço de venda por código do cadastro de exemplo (R$)
PRECOS = {
    "1001": 27.90, "1002": 8.49, "1003": 5.29, "1004": 18.90, "1005": 21.50, "1006": 7.99, "1007": 9.80,
    "1008": 32.00, "1009": 2.79, "1010": 4.99, "1011": 21.90, "1012": 6.49, "1013": 64.90, "1014": 7.90,
    "1015": 13.90, "1016": 6.99, "1017": 49.90, "1018": 69.90, "1019": 4.59, "1020": 8.99, "1021": 3.79,
    "1022": 9.49, "1023": 12.90, "1024": 24.90, "1025": 17.90, "1026": 2.99, "1027": 10.49, "1028": 3.29,
    "1029": 2.49, "1030": 159.90, "1031": 14.90, "1032": 119.90, "1033": 9.90, "1034": 6.90,
}
# vendidos no PDV da loja (só esses voltam quando filtrar_apenas_omiepdv fica no padrão "S")
PDV = {"1001", "1003", "1015", "1016", "1027"}

# itens que a empresa tem no cadastro mas não revende (tipoItem do SPED)
FORA = [
    ("UC01", "PAPEL SULFITE A4 RESMA 500 FOLHAS", "4802.56.10", "PCT", "07", 29.90),
    ("UC02", "DETERGENTE PARA LIMPEZA DA LOJA 5L", "3402.50.00", "GL", "07", 34.90),
    ("UC03", "BOBINA TERMICA PARA O CAIXA 80MM", "4811.90.90", "UN", "07", 4.50),
    ("IM01", "BALANCA ELETRONICA DO CAIXA 15KG", "8423.81.10", "UN", "08", 1890.00),
    ("IM02", "FREEZER HORIZONTAL 2 PORTAS 500L", "8418.30.00", "UN", "08", 4290.00),
    ("EM01", "SACOLA PLASTICA PERSONALIZADA", "3923.21.90", "MIL", "02", 89.00),
    ("SV01", "ENTREGA EM DOMICILIO", "", "SV", "09", 9.90),
    ("SV02", "MONTAGEM DE CESTA DE NATAL", "", "SV", "09", 25.00),
]


def _ean(seq: int) -> str:
    """EAN-13 de circulação restrita (prefixo 200) com dígito verificador."""
    corpo = f"200{seq:09d}"
    soma = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(corpo))
    return corpo + str((10 - soma % 10) % 10)


def _produto(n: int, codigo: str, descricao: str, ncm: str, unidade: str, tipo: str, valor: float,
             inativo: str = "N", ean: str = "") -> dict:
    return {
        "codigo_produto": 3_700_000_000 + n, "codigo_produto_integracao": "", "codigo": codigo,
        "descricao": descricao, "unidade": unidade, "ncm": ncm, "ean": ean, "valor_unitario": valor,
        "tipoItem": tipo, "inativo": inativo, "bloqueado": "N", "importado_api": "N", "marca": "",
        "descr_detalhada": "", "codigo_familia": 0, "descricao_familia": "",
        "recomendacoes_fiscais": {"origem_mercadoria": "0", "id_cest": "", "market_place": "N"},
        "info": {"dInc": "15/03/2024", "hInc": "09:12:40", "uInc": "DEMO", "dAlt": "02/12/2026", "hAlt": "17:45:03",
                 "uAlt": "DEMO", "cImpAPI": "N"},
        "_pdv": codigo in PDV,
    }


@lru_cache(maxsize=1)
def _catalogo() -> tuple[dict, ...]:
    linhas = lt.ler_planilha(lt.CADASTRO_EXEMPLO.read_bytes(), lt.CADASTRO_EXEMPLO.name)
    texto = lt.CADASTRO_EXEMPLO.read_text(encoding="utf-8-sig")
    unidades = {r["Código"]: r["Unidade"] for r in csv.DictReader(io.StringIO(texto), delimiter=";")}
    for l in linhas:
        l["unidade"] = unidades.get(l["codigo"]) or "UN"
    itens, n = [], 0
    for l in linhas:
        n += 1
        pesado = l["unidade"] == "KG"        # vendido na balança: sem código de barras próprio
        itens.append(_produto(n, l["codigo"], l["descricao"], l["ncm"], l["unidade"], "00",
                              PRECOS.get(l["codigo"], 9.90), ean="" if pesado else _ean(n)))
    for l in linhas:                       # a versão antiga de cada mercadoria, fora de linha
        n += 1
        itens.append(_produto(n, l["codigo"] + "-A", l["descricao"] + " (EMBALAGEM ANTIGA)", l["ncm"],
                              l["unidade"], "00", PRECOS.get(l["codigo"], 9.90), inativo="S"))
        n += 1
        itens.append(_produto(n, l["codigo"] + "-P", l["descricao"] + " PROMOCIONAL LEVE 3 PAGUE 2", l["ncm"],
                              l["unidade"], "00", PRECOS.get(l["codigo"], 9.90), inativo="S"))
    for codigo, descricao, ncm, unidade, tipo, valor in FORA:
        n += 1
        itens.append(_produto(n, codigo, descricao, ncm, unidade, tipo, valor))
    itens.sort(key=lambda p: p["codigo"])            # o Omie ordena por código quando não vem ordenar_por
    return tuple(itens)


def _publico(p: dict) -> dict:
    return {k: v for k, v in copy.deepcopy(p).items() if not k.startswith("_")}


def chamar(metodo: str, param: dict, app_key: str, app_secret: str) -> dict:
    """Mesma assinatura do omie._post: o conector usa esta função no lugar da chamada HTTP."""
    if metodo not in ("ListarProdutos", "ListarProdutosResumido"):
        raise omie.OmieErro(f"O Omie de demonstração não tem o método {metodo}.")
    try:
        por = int(param.get("registros_por_pagina") or MAXIMO_POR_PAGINA)
        pagina = int(param.get("pagina") or 1)
    except (TypeError, ValueError):
        raise omie.OmieErro("O Omie recusou a chamada: pagina e registros_por_pagina devem ser números.") from None
    por = MAXIMO_POR_PAGINA if por <= 0 or por > MAXIMO_POR_PAGINA else por
    itens = _catalogo()
    if (param.get("filtrar_apenas_omiepdv") or "S").upper() == "S":
        itens = tuple(p for p in itens if p["_pdv"])
    total = len(itens)
    total_paginas = max(1, -(-total // por))
    if pagina < 1 or pagina > total_paginas:
        raise omie.OmieErro(f"O Omie recusou a chamada: não existem registros para a página [{pagina}]!")
    pedaco = [_publico(p) for p in itens[(pagina - 1) * por:pagina * por]]
    base = {"pagina": pagina, "total_de_paginas": total_paginas, "registros": len(pedaco), "total_de_registros": total}
    if metodo == "ListarProdutosResumido":
        return {**base, "produto_servico_resumido": [
            {k: p[k] for k in ("codigo_produto", "codigo_produto_integracao", "codigo", "descricao", "valor_unitario")}
            for p in pedaco]}
    return {**base, "produto_servico_cadastro": pedaco}


def testar_conexao(app_key: str, app_secret: str) -> int:
    return omie.testar_conexao(app_key, app_secret, chamar=chamar)


def listar_produtos(app_key: str, app_secret: str, limite: int = 300) -> tuple[list[dict], list[str]]:
    return omie.listar_produtos(app_key, app_secret, limite, chamar=chamar)
